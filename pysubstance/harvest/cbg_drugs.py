"""CBG-MEB (Netherlands) drug product scraper — migrated onto the engine.

Dutch national drug registry — Dutch-language brand names, active
ingredients, ATC codes, dispensing status. Single bulk pipe-delimited CSV
download + parse, so it is modelled as one page: :meth:`fetch` downloads and
parses the whole file and returns ``(all_rows, None)`` on cursor 0. Rows with
an empty ``PRODUCTNAAM`` are dropped, exactly as in the original.

The original never deduplicated rows, so ``id_field`` is left empty.

Schema per row:
  registratienummer, productnaam, inschrijvingsdatum, handelsvergunninghouder,
  afleverstatus, farmaceutischevorm, atc, werkzamestoffen, language

TLS verification is disabled, matching the original's ``verify=False`` +
``urllib3.disable_warnings``.

Run it::

    python -m harvestkit cbg_drugs [--output DIR]
"""
from __future__ import annotations

import csv
import io
from typing import List

import requests

from harvestkit.engine import Page, Source, register, run_cli

from pysubstance.harvest._checks import need_rows, need_whole, read_table

CSV_URL = "https://www.geneesmiddeleninformatiebank.nl/metadata.csv"

COLUMNS = {field: field.upper() for field in (
    "registratienummer", "productnaam", "inschrijvingsdatum", "handelsvergunninghouder",
    "afleverstatus", "farmaceutischevorm", "atc", "werkzamestoffen")}


@register
class CbgDrugsSource(Source):
    name = "cbg_drugs"
    id_field = ""
    default_delay = 0.0

    def initial_cursor(self) -> int:
        return 0

    def fetch(self, cursor: int) -> Page:
        if cursor is None:
            return [], None

        import urllib3
        urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

        s = requests.Session()
        s.headers["User-Agent"] = (
            "Mozilla/5.0 (X11; Linux x86_64; rv:120.0) Gecko/20100101 Firefox/120.0"
        )
        r = s.get(CSV_URL, timeout=120, verify=False, stream=True)
        r.raise_for_status()

        raw = b""
        for chunk in r.iter_content(65536):
            raw += chunk
        need_whole(self.name, r)
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            text = raw.decode("latin-1")

        reader = csv.reader(io.StringIO(text), delimiter="|")
        rows: List[dict] = [
            {**row, "language": "nl"}
            for row in read_table(self.name, next(reader, []), reader, COLUMNS) if row["productnaam"]]
        need_rows(self.name, rows)
        return rows, None


if __name__ == "__main__":
    raise SystemExit(run_cli(CbgDrugsSource))
