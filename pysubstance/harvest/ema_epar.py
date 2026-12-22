"""EMA European Public Assessment Report (EPAR) scraper — migrated onto the
engine.

Downloads the EMA medicines output Excel file and extracts all authorised
medicine records. Single bulk download + parse, so it is modelled as one
page: :meth:`fetch` downloads and parses the whole workbook and returns
``(all_rows, None)`` on cursor 0.

Lines about the report come before the header. Each field is read by the name
of its column; a header without one of them stops the run. A veterinary
medicine has its ATCvet code in ``atc_code``.

The original never deduplicated rows, so ``id_field`` is left empty.

Schema per row:
  medicine_name, inn_common_name, active_substance, product_number,
  authorisation_status, atc_code, therapeutic_area, date_of_authorisation,
  generic, orphan, biosimilar, url

Run it::

    python -m harvestkit ema_epar [--output DIR]
"""
from __future__ import annotations

import io
from typing import Iterator

from harvestkit.engine import Page, Source, _HttpMixin, register, run_cli

from pysubstance.harvest._checks import need_rows, need_zip, read_table

XLSX_URL = (
    "https://www.ema.europa.eu/en/documents/report/"
    "medicines-output-medicines-report_en.xlsx"
)

COLUMNS = {
    "medicine_name": ("Name of medicine", "Medicine name"),
    "inn_common_name": "International non-proprietary name (INN) / common name",
    "active_substance": "Active substance",
    "product_number": ("EMA product number", "Product number"),
    "authorisation_status": ("Medicine status", "Authorisation status"),
    "atc_code": ("ATC code (human)", "ATC code"),
    "atcvet_code": "ATCvet code (veterinary)",
    "therapeutic_area": ("Therapeutic area (MeSH)", "Therapeutic area"),
    "date_of_authorisation": "Marketing authorisation date",
    "generic": "Generic",
    "orphan": ("Orphan medicine", "Orphan"),
    "biosimilar": "Biosimilar",
    "url": ("Medicine URL", "URL"),
}


def _parse_xlsx(xlsx_bytes: bytes) -> Iterator[dict]:
    import openpyxl

    wb = openpyxl.load_workbook(io.BytesIO(xlsx_bytes), data_only=True, read_only=True)
    rows = wb.active.iter_rows(values_only=True)
    # A few lines about the report come before the header.
    header = next((r for r in rows if sum(c is not None for c in r) > 4), ())
    for row in read_table("ema_epar", header, rows, COLUMNS, pad=True):
        veterinary = row.pop("atcvet_code")
        yield {**row, "atc_code": row["atc_code"] or veterinary}
    wb.close()


@register
class EmaEparSource(_HttpMixin, Source):
    name = "ema_epar"
    id_field = ""
    default_delay = 1.0

    def initial_cursor(self) -> int:
        return 0

    def session(self):
        if self._session is None:
            try:
                from unblock_requests import CloudflareSession
                s = CloudflareSession()
            except Exception:
                import requests
                s = requests.Session()
            s.headers.update({
                "User-Agent": "Mozilla/5.0 (X11; Linux x86_64; rv:120.0) Gecko/20100101 Firefox/120.0",
                "Accept": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet, */*",
            })
            self._session = s
        return self._session

    def fetch(self, cursor: int) -> Page:
        if cursor is None:
            return [], None

        r = self.session().get(XLSX_URL, timeout=120, stream=True)
        r.raise_for_status()
        chunks = []
        for chunk in r.iter_content(chunk_size=65536):
            if chunk:
                chunks.append(chunk)
        xlsx_bytes = b"".join(chunks)

        rows = list(_parse_xlsx(need_zip(self.name, xlsx_bytes)))
        need_rows(self.name, rows)
        return rows, None


if __name__ == "__main__":
    raise SystemExit(run_cli(EmaEparSource))
