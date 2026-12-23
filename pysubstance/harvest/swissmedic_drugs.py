"""Swissmedic (Switzerland) approved drug list scraper — migrated onto the engine.

Downloads the official "Zugelassene Arzneimittel" xlsx from swissmedic.ch,
yielding German/French drug names, registration numbers, ATC-like
therapeutic codes, and dispensing categories.

Schema per row:
  zulassungsnummer, bezeichnung, zulassungsinhaber, heilmittelcode,
  abgabekategorie, erstzulassung, language

Single whole-dataset fetch — the XLSX is scraped/downloaded once, cached to
``{output_dir}/_swissmedic_drugs.xlsx`` (exactly like the original), then
every row is parsed and returned in one shot with ``next_cursor=None``,
mirroring how ``who_atc`` is migrated. TLS verification is disabled,
matching the original's ``verify=False`` + ``urllib3.disable_warnings``.

Run it::

    python -m harvestkit swissmedic_drugs [--output DIR]
"""
from __future__ import annotations

import re
from typing import Any, List
from urllib.parse import urljoin

from harvestkit.engine import Source, _HttpMixin, Page, register, run_cli

from pysubstance.harvest._checks import cached_zip, cell, need_rows, read_table

LISTS_PAGE = (
    "https://www.swissmedic.ch/de/therapeutic-products-lists-data/"
    "listen-und-verzeichnisse/verzeichnisse-humanarzneimittel.html"
)
#: "Zugelassene Arzneimittel HAM_ind": the human medicines with an indication.
_LIST_NAME = "zugelassene_arzneimittel%20ham_ind"
HEADER_ROW = 7
#: The German half of each bilingual header.
COLUMNS = {
    "zulassungsnummer": "Zulassungs-nummer",
    "bezeichnung": "Bezeichnung des Arzneimittels",
    "zulassungsinhaber": "Zulassungsinhaberin",
    "heilmittelcode": "Heilmittelcode",
    "abgabekategorie": "Abgabekategorie Arzneimittel",
    "erstzulassung": "Erstzulassungs-datum Arzneimittel",
}


def _find_xlsx_url(html: str) -> str:
    """Return the address of the current list, which changes each month."""
    from bs4 import BeautifulSoup

    for a in BeautifulSoup(html, "html.parser").find_all("a", href=True):
        if _LIST_NAME in a["href"].lower() and ".xlsx" in a["href"].lower():
            return urljoin(LISTS_PAGE, a["href"])
    raise ValueError(f"[swissmedic_drugs] no link to the list on {LISTS_PAGE}")


def _german(header: Any) -> str:
    """The German name is before the first empty line of a bilingual header."""
    return re.sub(r"-\s+", "-", re.split(r"\n\s*\n", cell(header))[0].strip())


def _parse_workbook(ws) -> List[dict]:
    """Parse rows from the Swissmedic XLSX worksheet."""
    header, *rows = ws.iter_rows(min_row=HEADER_ROW, values_only=True)
    return [{**row, "language": "de-CH"}
            for row in read_table("swissmedic_drugs", map(_german, header), rows, COLUMNS, pad=True)
            if row["bezeichnung"]]


@register
class SwissmedicDrugsSource(_HttpMixin, Source):
    name = "swissmedic_drugs"
    id_field = ""
    default_delay = 0.0

    user_agent = "Mozilla/5.0 (X11; Linux x86_64; rv:120.0) Gecko/20100101 Firefox/120.0"
    accept = "text/html,application/xhtml+xml"

    def session(self):
        if self._session is None:
            import requests
            s = requests.Session()
            s.headers["User-Agent"] = self.user_agent
            s.verify = False
            self._session = s
        return self._session

    def initial_cursor(self) -> int:
        return 0

    def fetch(self, cursor: int) -> Page:
        import urllib3
        import openpyxl

        urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

        output_dir = self._output_dir
        output_dir.mkdir(parents=True, exist_ok=True)

        def download() -> bytes:
            self.throttle.wait()
            r = self.session().get(LISTS_PAGE, timeout=30, verify=False)
            r.raise_for_status()
            url = _find_xlsx_url(r.text)

            self.throttle.wait()
            r = self.session().get(url, timeout=120, verify=False)
            r.raise_for_status()
            return r.content

        cache_xlsx = cached_zip(self.name, output_dir / "_swissmedic_drugs.xlsx", download)
        wb = openpyxl.load_workbook(cache_xlsx, read_only=True, data_only=True)
        ws = wb.active
        rows = _parse_workbook(ws)
        wb.close()

        need_rows(self.name, rows)
        return rows, None


if __name__ == "__main__":
    raise SystemExit(run_cli(SwissmedicDrugsSource))
