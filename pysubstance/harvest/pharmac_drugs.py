"""PHARMAC (New Zealand) Pharmaceutical Schedule scraper — migrated onto the
engine.

Downloads the Community Medicines sheet from the PHARMAC CPSReporting xlsx,
yielding subsidised generic/brand medicine names. Single bulk XLSX download,
saved as ``{output_dir}/_pharmac_drugs.xlsx``,
then parsed and returned in one shot with ``next_cursor=None``.

The original deduplicated on the composite key ``(chemical, presentation,
brand)`` rather than a single column, so ``id_field`` is left empty and the
same composite-key dedup is reproduced manually inside :meth:`fetch` (the
whole dataset is one page anyway, so this preserves identical output).
DEVIATION: resume-granularity coarsens from "per-row" (original's in-memory
`seen` set, persisted only via the completed whole-file checkpoint) to
"whole dataset" — same as the original in practice, since it was always a
single-shot crawl with no partial resume either.

Schema per row:
  chemical, presentation, brand, pharmacode, nzmt_ctpp_id,
  subsidy, fully_subsidised, language

Run it::

    python -m harvestkit pharmac_drugs [--output DIR]
"""
from __future__ import annotations

from typing import BinaryIO, List

from harvestkit.engine import Page, Source, register, run_cli

from pysubstance.harvest._checks import need_rows, read_table, read_zip

XLSX_URL = "https://schedule.pharmac.govt.nz/latest/CPSReporting.xlsx"
SHEET_NAME = "Community Medicines"
HEADER_ROW = 3
COLUMNS = {
    "chemical": "Chemical",
    "presentation": "Presentation",
    "brand": "Brand",
    "pharmacode": "Pharmacode",
    "nzmt_ctpp_id": "NZMT CTPP ID",
    "subsidy": "Subsidy",
    "fully_subsidised": "Fully subsidised",
}


def _parse_workbook(ws) -> List[dict]:
    header, *rows = ws.iter_rows(min_row=HEADER_ROW, values_only=True)
    seen: set = set()
    rows_out: List[dict] = []
    for row in read_table("pharmac_drugs", header, rows, COLUMNS, pad=True):
        dedup_key = (row["chemical"], row["presentation"], row["brand"])
        if not row["chemical"] or dedup_key in seen:
            continue
        seen.add(dedup_key)
        rows_out.append({**row, "language": "en-NZ"})
    return rows_out


def _read_file(file: BinaryIO) -> List[dict]:
    import openpyxl

    wb = openpyxl.load_workbook(file, read_only=True, data_only=True)
    if SHEET_NAME not in wb.sheetnames:
        raise ValueError(f"Sheet '{SHEET_NAME}' not found; available: {wb.sheetnames}")
    rows = _parse_workbook(wb[SHEET_NAME])
    need_rows("pharmac_drugs", rows)
    return rows


@register
class PharmacDrugsSource(Source):
    name = "pharmac_drugs"
    id_field = ""
    default_delay = 0.0

    def initial_cursor(self) -> int:
        return 0

    def fetch(self, cursor: int) -> Page:
        if cursor is None:
            return [], None

        import requests

        output_dir = self._output_dir
        output_dir.mkdir(parents=True, exist_ok=True)

        def download() -> bytes:
            s = requests.Session()
            s.headers["User-Agent"] = (
                "Mozilla/5.0 (X11; Linux x86_64; rv:120.0) Gecko/20100101 Firefox/120.0"
            )
            r = s.get(XLSX_URL, timeout=120)
            r.raise_for_status()
            return r.content

        return read_zip(self.name, output_dir / "_pharmac_drugs.xlsx", download, _read_file), None


if __name__ == "__main__":
    raise SystemExit(run_cli(PharmacDrugsSource))
