"""Swissmedic (Switzerland) approved drug list scraper — migrated onto the engine.

Downloads the official "Erweiterte Arzneimittelliste" xlsx from swissmedic.ch.
It has the products of the list "Zugelassene Arzneimittel", and also their ATC
code and their active substances.

Schema per row:
  zulassungsnummer, bezeichnung, zulassungsinhaber, heilmittelcode,
  abgabekategorie, erstzulassung, atc_code, wirkstoffe, language

``heilmittelcode`` is a category, for example "Synthetikum". ``wirkstoffe`` has
the Latin names of the active substances, with a comma between them.

Single whole-dataset fetch — the XLSX is downloaded to
``{output_dir}/_swissmedic_extended.xlsx``, then every row is parsed and
returned in one shot with ``next_cursor=None``. TLS verification is disabled,
matching the original's ``verify=False`` + ``urllib3.disable_warnings``.

Run it::

    python -m harvestkit swissmedic_drugs [--output DIR]
"""
from __future__ import annotations

import re
from typing import Any, BinaryIO, List
from urllib.parse import urljoin

from harvestkit.engine import Source, _HttpMixin, Page, register, run_cli

from pysubstance.harvest._checks import cell, need_rows, read_table, read_zip

LISTS_PAGE = (
    "https://www.swissmedic.ch/de/therapeutic-products-lists-data/"
    "listen-und-verzeichnisse/verzeichnisse-humanarzneimittel.html"
)
#: "Erweiterte Arzneimittelliste HAM_ind": the human medicines with an indication.
_LIST_NAME = "erweiterte_arzneimittelliste%20ham_ind"
HEADER_ROW = 7
#: The German half of each bilingual header.
COLUMNS = {
    "zulassungsnummer": "Zulassungs-nummer",
    "bezeichnung": "Bezeichnung des Arzneimittels",
    "zulassungsinhaber": "Zulassungsinhaberin",
    "heilmittelcode": "Heilmittelcode",
    "abgabekategorie": "Abgabekategorie Arzneimittel",
    "erstzulassung": "Erstzulassungs-datum Arzneimittel",
    "atc_code": "ATC-Code",
    "wirkstoffe": "Wirkstoff(e)",
}


def _find_xlsx_url(html: str) -> str:
    """Return the address of the current list, which changes each month."""
    from bs4 import BeautifulSoup

    for a in BeautifulSoup(html, "html.parser").find_all("a", href=True):
        if _LIST_NAME in a["href"].lower() and ".xlsx" in a["href"].lower():
            return urljoin(LISTS_PAGE, a["href"])
    raise ValueError(f"[swissmedic_drugs] no link to the list on {LISTS_PAGE}")


def _german(header: Any) -> str:
    """The German name is before the first empty line of a bilingual header, or before "Date"."""
    return re.sub(r"-\s+", "-", re.split(r"\n\s*\n|\n(?=Date )", cell(header))[0].strip())


def _parse_workbook(ws) -> List[dict]:
    """Parse rows from the Swissmedic XLSX worksheet."""
    header, *rows = ws.iter_rows(min_row=HEADER_ROW, values_only=True)
    return [{**row, "language": "de-CH"}
            for row in read_table("swissmedic_drugs", map(_german, header), rows, COLUMNS, pad=True)
            if row["bezeichnung"]]


def _read_file(file: BinaryIO) -> List[dict]:
    import openpyxl

    rows = _parse_workbook(openpyxl.load_workbook(file, read_only=True, data_only=True).active)
    need_rows("swissmedic_drugs", rows)
    return rows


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

        return read_zip(self.name, output_dir / "_swissmedic_extended.xlsx", download, _read_file), None


if __name__ == "__main__":
    raise SystemExit(run_cli(SwissmedicDrugsSource))
