"""FASS (Sweden) drug product scraper — migrated onto the engine.

Swedish drug database — Swedish-language brand names, dosage forms, NPL IDs.
Scrapes alphabetical listing pages a-z, one page per letter (no numeric
pagination), so the cursor is a letter index rather than an offset.

Schema per row:
  trade_name, dosage_form, manufacturer, npl_id, product_url, language

Mirrors the original's per-page (per-letter) in-memory dedup of
``(trade_name, npl_id)`` pairs — reset every run, not persisted across
restarts, matching the original which recreated ``seen = set()`` at the
start of every ``crawl()`` call. TLS verification is disabled, matching the
original's ``verify=False`` + ``urllib3.disable_warnings``.

Run it::

    python -m harvestkit fass_drugs [--output DIR] [--delay SECS]
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

from harvestkit.engine import Source, _HttpMixin, Page, register, run_cli

from pysubstance.harvest._checks import need_rows, need_share

BASE_URL = "https://fass.se/products/{letter}"
LETTERS = list("abcdefghijklmnopqrstuvwxyz")
NPL_RE = re.compile(r"/product/(\d+)")


def _parse_letter_page(soup, seen: set) -> List[Dict[str, Any]]:
    """Extract drug rows from a FASS letter listing page.

    Each trade name is the ``<summary>`` before a list; each link of the list has
    the dosage form and the company in two ``<span>``.

    Raises:
        ValueError: the page has another layout.
    """
    rows = []
    links = [a for a in soup.select("li a") if NPL_RE.search(a.get("href", ""))]
    for a in links:
        href = a["href"]
        npl_id = NPL_RE.search(href).group(1)
        product_url = href if href.startswith("http") else f"https://fass.se{href}"
        spans = [span.get_text(strip=True) for span in a.select("span")]
        heading = a.find_parent(["ol", "ul"]).find_previous_sibling()
        if len(spans) != 2 or not all(spans) or heading is None or heading.name != "summary":
            raise ValueError(f"[fass_drugs] the layout changed at {href}")
        dosage_form, manufacturer = spans
        trade_name = heading.get_text(strip=True)

        key = (trade_name, npl_id)
        if key in seen:
            continue
        seen.add(key)

        rows.append({
            "trade_name": trade_name,
            "dosage_form": dosage_form,
            "manufacturer": manufacturer,
            "npl_id": npl_id,
            "product_url": product_url,
            "language": "sv",
        })
    # Nearly each dosage form has a strength, and nearly no company has a digit.
    need_share("fass_drugs", rows, lambda r: re.search(r"\d", r["dosage_form"]), 0.5, "a strength in the first span")
    return rows


@register
class FassDrugsSource(_HttpMixin, Source):
    name = "fass_drugs"
    id_field = ""
    default_delay = 0.3

    user_agent = "Mozilla/5.0 (X11; Linux x86_64; rv:120.0) Gecko/20100101 Firefox/120.0"
    accept = "text/html,application/xhtml+xml"

    def __init__(self, *, delay: Optional[float] = None) -> None:
        super().__init__(delay=delay)
        self._seen: set = set()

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
        from bs4 import BeautifulSoup
        urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

        idx = int(cursor)
        if idx >= len(LETTERS):
            return [], None

        letter = LETTERS[idx]
        url = BASE_URL.format(letter=letter)
        self.throttle.wait()
        r = self.session().get(url, timeout=60, verify=False)
        r.raise_for_status()

        soup = BeautifulSoup(r.text, "html.parser")
        need_rows(self.name, soup.select('li a[href*="/product/"]'), f"products on {url}")
        rows = _parse_letter_page(soup, self._seen)

        return rows, idx + 1


if __name__ == "__main__":
    raise SystemExit(run_cli(FassDrugsSource))
