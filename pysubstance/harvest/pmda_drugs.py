"""PMDA (Japan) approved drug list scraper — migrated onto the engine.

Scrapes the PMDA English review pages for approved drugs, yielding brand
names, non-proprietary (INN/generic) names, and approval dates.

The whole list is on one page, in one table for each letter:
  https://www.pmda.go.jp/english/review-services/reviews/approved-information/drugs/0001.html

Schema per row:
  brand_name, nonproprietary_name, approved_in, language, country

A page without such a table stops the run with an error.

Run it::

    python -m harvestkit pmda_drugs [--output DIR] [--delay SECS]
"""
from __future__ import annotations

from typing import List

from harvestkit.engine import PaginatedHTMLSource, Page, register, run_cli

from pysubstance.harvest._checks import need_rows, read_table

LIST_URL = (
    "https://www.pmda.go.jp/english/review-services/reviews/"
    "approved-information/drugs/0001.html"
)
COLUMNS = {
    "brand_name": "Brand Name",
    "nonproprietary_name": "Non-proprietary Name",
    "approved_in": "Approved In",
}


def _parse_page(soup) -> List[dict]:
    """Extract drug rows from a PMDA approved-drug HTML page."""
    results = []
    for table in soup.find_all("table"):
        header, *lines = [[c.get_text(" ", strip=True) for c in tr.find_all(["td", "th"])]
                          for tr in table.find_all("tr")] or [[]]
        # The page has other tables; a drug table has one of the columns at least.
        if not {c.casefold() for c in header} & {c.casefold() for c in COLUMNS.values()}:
            continue
        for row in read_table("pmda_drugs", header, lines, COLUMNS):
            if row["brand_name"] or row["nonproprietary_name"]:
                results.append({**row, "language": "en", "country": "JP"})
    return results


@register
class PMDADrugsSource(PaginatedHTMLSource):
    name = "pmda_drugs"
    id_field = ""
    default_delay = 0.0

    user_agent = (
        "Mozilla/5.0 (X11; Linux x86_64; rv:120.0) Gecko/20100101 Firefox/120.0"
    )
    accept = "text/html,application/xhtml+xml"

    def parse_page(self, soup, page: int) -> List[dict]:
        return _parse_page(soup)

    def fetch(self, cursor: int) -> Page:
        from bs4 import BeautifulSoup

        if cursor != self.first_page:  # a checkpoint of a walk over further pages
            return [], None
        self.throttle.wait()
        resp = self.session().get(LIST_URL, timeout=self.timeout)
        resp.raise_for_status()
        rows = _parse_page(BeautifulSoup(resp.text, "html.parser"))
        need_rows(self.name, rows, "drug table")
        return rows, None


if __name__ == "__main__":
    raise SystemExit(run_cli(PMDADrugsSource))
