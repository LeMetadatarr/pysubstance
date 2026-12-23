"""Checks that stop a harvest when a source answers with something else.

A block page, a changed layout and a cut listing all arrive with status 200.
Each check raises ValueError, so the engine keeps the cursor and the next run
starts at the same place.
"""
from __future__ import annotations

import filecmp
import json
import logging
import os
import re
import shutil
import time
import uuid
import zipfile
import zlib
from datetime import date
from pathlib import Path
from typing import Any, BinaryIO, Callable, Collection, Dict, Iterable, Iterator, List, Mapping, Optional, Sequence, Union

import requests

from harvestkit.engine import deep_get

LOG = logging.getLogger(__name__)

#: Field -> the column it is read from. A tuple names the spellings that the
#: source has used for the same column.
Columns = Mapping[str, Union[str, Sequence[str]]]
Rows = List[Dict[str, Any]]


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


#: A live harvest writes its temporary files in one go, so one this many seconds old
#: belongs to a process that was killed.
STALE_PART_SECONDS = 3600


def _new_part(path: Path) -> Path:
    """A temporary name beside ``path`` that no other harvest uses. The stale ones are removed."""
    ours = re.compile(re.escape(path.name) + r"\.(?:[0-9a-f]{32}\.(?:part|spare)|part)")
    for file in path.parent.iterdir():
        if ours.fullmatch(file.name):
            try:
                if time.time() - file.stat().st_mtime > STALE_PART_SECONDS:
                    file.unlink()
            except OSError as exc:  # another harvest removed it, or it is in use
                LOG.debug("cannot remove the stale file %s: %s", file, exc)
    return path.with_name(f"{path.name}.{uuid.uuid4().hex}.part")


def _keep_as_old(path: Path, old: Path, seen: os.stat_result) -> None:
    """Copy ``path`` to ``old``, unless another harvest has put the file of ``seen`` there.

    A copy, not a move: ``path`` is never absent, and it stays when the new file
    cannot take its place.
    """
    spare = path.with_name(f"{path.name}.{uuid.uuid4().hex}.spare")
    try:
        shutil.copyfile(path, spare)
        # After the copy, so that a harvest that replaces ``path`` during it is seen.
        kept = old.stat() if old.exists() else None
        if not kept or (kept.st_size, kept.st_mtime_ns) != (seen.st_size, seen.st_mtime_ns):
            shutil.copystat(path, spare)  # last, because a spare file with an old date reads as stale
            # The date of ``seen``: another harvest may have replaced ``path`` by now, and a
            # third one knows the file of the user in ``old`` by its date.
            os.utime(spare, ns=(seen.st_atime_ns, seen.st_mtime_ns))
            os.replace(spare, old)
    finally:
        spare.unlink(missing_ok=True)


def read_zip(source: str, path: Path, download: Callable[[], bytes], read: Callable[[BinaryIO], Rows],
             copy: Optional[Callable[[], bytes]] = None,
             is_older: Optional[Callable[[Rows, Rows], bool]] = None) -> Rows:
    """Download a ZIP or workbook to ``path`` and return the rows that ``read`` gives.

    When the site gives no file that can be read, the saved one stands in, with
    a warning. ``copy`` gets the file from another place, and is asked only when
    no file is saved. A new file whose rows are older than the saved ones, by
    ``is_older``, is not used. The file that a new one replaces stays as ``<name>.old``.

    With ``PYSUBSTANCE_USE_SAVED=1`` a whole saved file is read without a request.
    """
    if path.parent.name == f"{source}.refresh":  # harvestkit --refresh collects in this folder of the dataset
        path = path.parent.parent / path.name
    old = path.with_name(path.name + ".old")
    # Before the check, so that a harvest that replaces ``path`` during it is seen.
    seen = path.stat() if path.exists() else None
    saved = next((p for p in (path, old) if p.exists() and _is_whole_zip(p)), None)

    def rows_of(file: Path) -> Rows:
        with open(file, "rb") as fh:
            return read(fh)

    def rows_of_saved(why: Any) -> Rows:
        LOG.warning("[%s] no new file (%s). The data is that of %s, saved on %s", source, why, saved,
                    date.fromtimestamp(saved.stat().st_mtime))
        return rows_of(saved)

    def save(data: bytes) -> Rows:
        part.write_bytes(need_zip(source, data))
        if not _is_whole_zip(part):
            raise ValueError(f"[{source}] the download is cut or damaged")
        rows = rows_of(part)
        if saved and is_older:
            try:
                saved_rows = rows_of(saved)
            except Exception:  # nothing to keep
                saved_rows = None
            if saved_rows and is_older(rows, saved_rows):
                raise ValueError(f"[{source}] the file of the site is older than the saved one")
        # Without ``seen``, ``path`` is the new file of another harvest, and not one of the user.
        if saved == path and seen and not filecmp.cmp(part, path, shallow=False):
            _keep_as_old(path, old, seen)
        os.replace(part, path)
        return rows

    if saved and os.environ.get("PYSUBSTANCE_USE_SAVED") == "1":
        return rows_of_saved("PYSUBSTANCE_USE_SAVED is set")
    part = _new_part(path)
    try:
        try:
            data = download()
        except (requests.RequestException, ValueError):
            if saved or copy is None:
                raise
            data = copy()
        return save(data)
    except Exception as exc:  # each fault of the new file, also a missing table or a broken workbook
        if not saved:
            raise
        return rows_of_saved(exc)
    finally:
        part.unlink(missing_ok=True)


def need_whole(source: str, response: requests.Response) -> None:
    """Raise when fewer bytes came than the site said. urllib3 before 2 does not compare them."""
    if response.raw.length_remaining:
        raise ValueError(f"[{source}] the answer is cut: {response.raw.length_remaining} bytes "
                         "of the Content-Length did not come")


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
