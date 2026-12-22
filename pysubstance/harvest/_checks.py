"""Checks that stop a harvest when a source answers with something else.

A block page, a changed layout and a cut listing all arrive with status 200.
Each check raises ValueError, so the engine keeps the cursor and the next run
starts at the same place.
"""
from __future__ import annotations

from typing import Any, Collection, Iterable, List

from harvestkit.engine import deep_get


def need_columns(source: str, found: Iterable[Any], needed: Iterable[str]) -> None:
    """Raise when a table does not have the columns that the rows are read from."""
    found = [str(c or "").strip().lstrip("\ufeff") for c in found or []]
    missing = [c for c in needed if c not in found]
    if missing:
        raise ValueError(f"[{source}] the table has no column {missing}; found {found[:30]}")


def need_rows(source: str, rows: Collection, what: str = "rows") -> None:
    if not rows:
        raise ValueError(f"[{source}] the answer has no {what}")


def need_zip(source: str, data: bytes) -> bytes:
    """Return ``data`` when it is a ZIP (an XLSX is one), else raise."""
    if not data.startswith(b"PK"):
        raise ValueError(f"[{source}] the download is not a ZIP or XLSX file: {data[:60]!r}")
    return data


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
