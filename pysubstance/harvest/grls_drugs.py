"""GRLS (Russia) drug registry scraper — migrated onto the engine.

Searches rosminzdrav.ru GRLS for drugs by Cyrillic letter (a-ya) and Latin
letter (a-z) via ASP.NET WebForms POST, parses result HTML tables. The
cursor is an index into the combined Cyrillic+Latin query list.

Schema per row:
  reg_number, trade_name, inn_mnn, manufacturer, country,
  form, dosage, query_letter, language, source

A drug that is found with two letters is stored once: a row that differs from a
stored one only in ``query_letter`` is left out.

A failed request, a page without the search form, or a first letter without a
drug stops the run; the next run starts at that letter.

Run it::

    python -m harvestkit grls_drugs [--output DIR] [--delay SECS]
"""
from __future__ import annotations

import json
import re
from typing import Any, Dict, List

from harvestkit.engine import Source, _HttpMixin, Page, register, run_cli

from pysubstance.harvest._checks import need_rows, read_table
from pysubstance.unified import load_jsonl

_SEARCH_URL = "https://grls.rosminzdrav.ru/GRLS.aspx"
_CYRILLIC = list("абвгдеёжзийклмнопрстуфхцчшщъыьэюя")
_LATIN = list("abcdefghijklmnopqrstuvwxyz")
_QUERIES = _CYRILLIC + _LATIN


def _get_viewstate(session, url: str):
    """Fetch the GRLS search page and extract ASP.NET hidden form fields."""
    r = session.get(url, timeout=60, verify=False)
    r.raise_for_status()
    return _form_fields(r.text), r.text


def _form_fields(html: str) -> Dict[str, str]:
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(html, "html.parser")
    fields = {}
    for name in ("__VIEWSTATE", "__VIEWSTATEGENERATOR",
                  "__VIEWSTATEENCRYPTED", "__EVENTVALIDATION"):
        tag = soup.find("input", {"name": name})
        if tag:
            fields[name] = tag.get("value", "")
    if "__VIEWSTATE" not in fields:
        raise ValueError("[grls_drugs] the page is not the GRLS search form")
    return fields


#: Each header matches the pattern of one field only.
_HEADERS = {
    "reg_number": r"номер.*регистр|регистр\w* номер|(№|номер) ру",
    "trade_name": r"торгов",
    "inn_mnn": r"\bмнн\b|\binn\b|международн",
    "manufacturer": r"производител|завод",
    "country": r"стран",
    "form": r"\bформ|лекарственн\w* форм",
    "dosage": r"дозиров",
}


def _parse_results(html: str) -> List[Dict[str, Any]]:
    """Parse the result table of a GRLS search.

    Raises:
        ValueError: a table of drugs lacks one of the columns.
    """
    from bs4 import BeautifulSoup

    for table in BeautifulSoup(html, "html.parser").find_all("table"):
        header, *lines = [[c.get_text(" ", strip=True) for c in tr.find_all(["td", "th"])]
                          for tr in table.find_all("tr")] or [[]]
        names = [next((f for f, p in _HEADERS.items() if re.search(p, c.lower())), c) for c in header]
        if not lines or not _HEADERS.keys() & set(names):
            continue
        return [{"language": "ru", "source": "grls", **row}
                for row in read_table("grls_drugs", names, lines, {f: f for f in _HEADERS})
                if row["trade_name"] or row["reg_number"]]
    return []


def _identity(row: Dict[str, Any]) -> str:
    """All fields of a row but the letter that found it."""
    return json.dumps({k: v for k, v in row.items() if k != "query_letter"}, sort_keys=True)


@register
class GrlsDrugsSource(_HttpMixin, Source):
    name = "grls_drugs"
    id_field = ""
    default_delay = 1.0
    _output_dir = None  # set by run()

    user_agent = "Mozilla/5.0 (X11; Linux x86_64; rv:120.0) Gecko/20100101 Firefox/120.0"
    accept = "text/html,application/xhtml+xml"

    def session(self):
        if self._session is None:
            try:
                from unblock_requests import CloudflareSession
                s = CloudflareSession()
            except Exception:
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

        idx = int(cursor)
        if idx >= len(_QUERIES):
            return [], None

        letter = _QUERIES[idx]
        next_cursor = idx + 1

        self.throttle.wait()
        fields, _ = _get_viewstate(self.session(), _SEARCH_URL)

        payload = {
            **fields,
            "ctl00$plate$txtMNN": letter,
            "ctl00$plate$btnSearch": "Найти",
        }
        self.throttle.wait()
        r = self.session().post(_SEARCH_URL, data=payload, timeout=60, verify=False)
        r.raise_for_status()
        _form_fields(r.text)

        rows = _parse_results(r.text)
        if idx == 0:  # a few letters are in no name, but "а" is in thousands
            need_rows(self.name, rows, f"drugs for {letter!r}")
        # read from the file, so that a resumed run knows them too
        stored = self._output_dir and self._output_dir / f"{self.name}.jsonl"
        seen = {_identity(row) for row in load_jsonl(self.name, self._output_dir)} \
            if stored and stored.exists() else set()
        fresh = []
        for row in rows:
            key = _identity(row)
            if key not in seen:
                seen.add(key)
                fresh.append({**row, "query_letter": letter})

        return fresh, next_cursor


if __name__ == "__main__":
    raise SystemExit(run_cli(GrlsDrugsSource))
