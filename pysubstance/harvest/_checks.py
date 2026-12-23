"""Checks that stop a harvest when a source answers with something else.

A block page, a changed layout and a cut listing all arrive with status 200.
Each check raises ValueError, so the engine keeps the cursor and the next run
starts at the same place.
"""
from __future__ import annotations

import json
import logging
import os
import re
import zipfile
import zlib
from datetime import date
from pathlib import Path
from typing import Any, Callable, Collection, Dict, Iterable, Iterator, List, Mapping, Optional, Sequence, Union

import requests

from harvestkit.engine import deep_get

LOG = logging.getLogger(__name__)

#: Field -> the column it is read from. A tuple names the spellings that the
#: source has used for the same column.
Columns = Mapping[str, Union[str, Sequence[str]]]


def _plain(name: Any) -> str:
    return " ".join(str("" if name is None else name).replace("\ufeff", "").split()).casefold()


def need_columns(source: str, found: Iterable[Any], needed: Columns) -> Dict[str, int]:
    """Return the position of the column of each field.

    ``found`` is the header of a table, or the keys of a JSON record.

    Raises:
        ValueError: a column is absent, or is there twice.
    """
    names = [_plain(c) for c in found]
    places, faults = {}, []
    for field, column in needed.items():
        spellings = {_plain(c) for c in ([column] if isinstance(column, str) else column)}
        hits = [i for i, name in enumerate(names) if name in spellings]
        if len(hits) == 1:
            places[field] = hits[0]
        else:
            faults.append(f"{column!r} ({'twice' if hits else 'absent'})")
    if faults:
        raise ValueError(f"[{source}] the layout changed: {', '.join(faults)}; found {names[:40]}")
    return places


def need_keys(source: str, record: Any, keys: Iterable[str]) -> None:
    """Raise when a JSON record does not have every key. A value can be null."""
    if not isinstance(record, dict):
        raise ValueError(f"[{source}] not a record: {str(record)[:120]}")
    need_columns(source, record, {k: k for k in keys})


def cell(value: Any) -> str:
    if value is None:
        return ""
    if hasattr(value, "date"):
        value = value.date()
    return str(value).strip()


def read_table(source: str, header: Iterable[Any], rows: Iterable[Sequence[Any]], needed: Columns,
               pad: bool = False) -> Iterator[Dict[str, str]]:
    """Yield the needed fields of each row, read by the name of their column.

    A spreadsheet can leave out empty cells at the end of a row; ``pad`` accepts
    that. Any other row of another width raises, because its cells are shifted.
    """
    header = list(header)
    places = need_columns(source, header, needed)
    for number, row in enumerate(rows, 1):
        cells = [cell(c) for c in row]
        if not any(cells):
            continue
        extra = cells[len(header):]
        if any(extra) or (not pad and len(cells) != len(header)):
            raise ValueError(f"[{source}] row {number} has {len(cells)} cells, the header has {len(header)}: "
                             f"{cells[:5]}")
        cells += [""] * (len(header) - len(cells))
        yield {field: cells[place] for field, place in places.items()}


def need_forms(source: str, table: str, rows: Iterable[Sequence[str]], width: int,
               forms: Mapping[int, str]) -> List[List[str]]:
    """Return the stripped rows of a table without a header, each one checked.

    ``forms`` holds a pattern for each column whose values have a known form.
    """
    patterns = {i: re.compile(p) for i, p in forms.items()}
    out = []
    for number, row in enumerate(rows, 1):
        cells = [c.strip() for c in row]
        if len(cells) != width:
            raise ValueError(f"[{source}] {table}, row {number} has {len(cells)} columns, not {width}: {cells[:5]}")
        for i, pattern in patterns.items():
            if not pattern.fullmatch(cells[i]):
                raise ValueError(f"[{source}] {table}, row {number}: column {i + 1} has {cells[i][:60]!r}")
        out.append(cells)
    need_rows(source, out, table)
    return out


def need_share(source: str, rows: Collection[Any], test: Callable[[Any], bool], share: float, what: str) -> None:
    """Raise when less than ``share`` of the rows pass ``test``."""
    passed = sum(1 for row in rows if test(row))
    if passed < share * len(rows):
        raise ValueError(f"[{source}] only {passed} of {len(rows)} rows have {what}")


def need_seen(source: Any, rows: Iterable[Dict[str, Any]], fields: Iterable[str]) -> None:
    """At the end of a harvest, raise when no row at all has a value in a field.

    A record can honestly lack such a field, so only the whole harvest shows
    that the source renamed it. ``rows`` are those not yet written.
    """
    left = set(fields)

    def look(row: Dict[str, Any]) -> None:
        left.difference_update([f for f in left if row.get(f) not in (None, "", [], {})])

    for row in rows:
        look(row)
    path = Path(source._output_dir) / f"{source.dataset_name or source.name}.jsonl"
    if left and path.exists():
        with open(path, encoding="utf-8") as fh:
            for line in fh:
                look(json.loads(line))
                if not left:
                    break
    if left:
        raise ValueError(f"[{source.name}] no record of the whole harvest has {sorted(left)}")


def need_rows(source: str, rows: Collection, what: str = "rows") -> None:
    if not rows:
        raise ValueError(f"[{source}] the answer has no {what}")


def need_zip(source: str, data: bytes) -> bytes:
    """Return ``data`` when it is a ZIP (an XLSX is one), else raise."""
    if not data.startswith(b"PK"):
        raise ValueError(f"[{source}] the download is not a ZIP or XLSX file: {data[:60]!r}")
    return data


def _is_whole_zip(path: Path) -> bool:
    try:
        with zipfile.ZipFile(path) as zf:
            return zf.testzip() is None
    except (zipfile.BadZipFile, zlib.error, EOFError, OSError, NotImplementedError):
        return False


def fresh_zip(source: str, path: Path, download: Callable[[], bytes],
              copy: Optional[Callable[[], bytes]] = None) -> Path:
    """Download ``path`` and return it.

    When the site gives no whole file, an earlier one stands in, with a warning.
    ``copy`` gets the file from another place, and is asked only when there is
    no earlier file, because it can be older. The file gets its name only when
    it is whole, so a killed run leaves no damaged file under that name.
    """
    part = path.with_name(path.name + ".part")

    def save(data: bytes) -> None:
        part.write_bytes(need_zip(source, data))
        if not _is_whole_zip(part):
            raise ValueError(f"[{source}] the download is cut or damaged")
        os.replace(part, path)

    try:
        save(download())
    except (requests.RequestException, ValueError) as exc:
        if path.exists() and _is_whole_zip(path):
            LOG.warning("[%s] no new file (%s). The data is that of %s, saved on %s", source, exc, path,
                        date.fromtimestamp(path.stat().st_mtime))
        elif copy is not None:
            save(copy())
        else:
            raise
    finally:
        part.unlink(missing_ok=True)
    return path


def need_whole(source: str, response: requests.Response) -> None:
    """Raise when fewer bytes came than the site said. urllib3 before 2 does not compare them."""
    said = response.headers.get("Content-Length")
    if said is not None and response.raw.tell() < int(said):
        raise ValueError(f"[{source}] the answer is cut: {response.raw.tell()} bytes came, the Content-Length is {said}")


def need_count(source: str, data: Any, path: str) -> int:
    """Return the total at ``path`` in a JSON answer."""
    value = deep_get(data, path)
    if value is None:
        raise ValueError(f"[{source}] the answer has no {path}: {str(data)[:120]}")
    return int(value)


def need_list(source: str, data: Any, path: str) -> List[Any]:
    """Return the record list at ``path`` in a JSON answer. It can be empty."""
    value = deep_get(data, path)
    if not isinstance(value, list):
        raise ValueError(f"[{source}] the answer has no list {path}: {str(data)[:120]}")
    return value
