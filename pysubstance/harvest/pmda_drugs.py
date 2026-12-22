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

from pysubstance.harvest._checks import need_rows

LIST_URL = (
    "https://www.pmda.go.jp/english/review-services/reviews/"
    "approved-information/drugs/0001.html"
)
# Expected table headers (case-insensitive partial match)
EXPECTED_HEADERS = {"brand name", "non-proprietary name", "approved in"}


def _parse_page(soup) -> List[dict]:
    """Extract drug rows from a PMDA approved-drug HTML page."""
    results = []

    for table in soup.find_all("table"):
        # Find the header row
        headers = []
        header_row = table.find("tr")
        if not header_row:
            continue
        for th in header_row.find_all(["th", "td"]):
            headers.append(th.get_text(strip=True).lower())

        # Check this table has the expected headers
        if not EXPECTED_HEADERS.issubset(set(headers)):
            continue

        # Map column indices
        try:
            brand_idx = next(i for i, h in enumerate(headers) if "brand name" in h)
            inn_idx = next(i for i, h in enumerate(headers) if "non-proprietary" in h)
            approved_idx = next(i for i, h in enumerate(headers) if "approved in" in h)
        except StopIteration:
            continue

        # Parse data rows (skip header row)
        tbody = table.find("tbody")
        row_source = tbody.find_all("tr") if tbody else table.find_all("tr")[1:]

        for tr in row_source:
            cells = tr.find_all(["td", "th"])
            if len(cells) <= max(brand_idx, inn_idx, approved_idx):
                continue
            brand = cells[brand_idx].get_text(strip=True)
            inn = cells[inn_idx].get_text(strip=True)
            approved = cells[approved_idx].get_text(strip=True)
            if (not brand and not inn) or brand.lower() == headers[brand_idx]:
                continue
            results.append({
                "brand_name": brand,
                "nonproprietary_name": inn,
                "approved_in": approved,
                "language": "en",
                "country": "JP",
            })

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
