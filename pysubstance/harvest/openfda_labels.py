"""openFDA drug-label bulk crawler.

Harvests FDA drug-label records from the openFDA API (no key; ~240 req/min).
The API caps ``skip`` at 25k and a year can hold more labels than that, so
records are harvested in per-month ``effective_time`` partitions (with one for
the years before, one for the years after and one for undated records), each
walked by offset. Resumable and deduplicated by ``set_id``. A partition that
the API answers with ``NOT_FOUND`` is empty; any other failure stops the run.

Run it::

    python -m harvestkit openfda_labels [--output DIR] [--delay SECS] [--limit N]
"""
from __future__ import annotations

from calendar import monthrange
from typing import Any, Dict, List, Optional

from harvestkit.engine import Page, PartitionedJSONSource, deep_get, register, run_cli

from pysubstance.harvest._checks import need_count, need_keys, need_list, need_seen


#: The API refuses a larger ``skip``.
MAX_SKIP = 25_000


def _error_code(response) -> str:
    try:
        return deep_get(response.json(), "error.code") or ""
    except ValueError:  # not JSON: a proxy or a block page answered
        return ""


#: Row field -> the field of the label. Not every label has each one.
_SECTIONS = {f: f for f in (
    "indications_and_usage", "warnings", "boxed_warning", "dosage_and_administration",
    "drug_interactions", "adverse_reactions", "description", "active_ingredient",
    "inactive_ingredient", "spl_product_data_elements")}
#: The first value is kept.
_FIRST = {f: f for f in ("brand_name", "generic_name", "manufacturer_name", "product_type")}
_LISTS = {"route": "route", "substance_name": "substance_name", "unii": "unii",
          "application_number": "application_number", "rxcui": "rxcui", "ndc": "package_ndc",
          "spl_id": "spl_id"}


@register
class OpenFDALabels(PartitionedJSONSource):
    name = "openfda_labels"
    id_field = "set_id"
    default_delay = 0.26  # ~230 req/min, under the 240 cap

    base = "https://api.fda.gov/drug/label.json"
    results_key = "results"
    page_size = 100
    skip_param = "skip"
    limit_param = "limit"

    def session(self):
        # openFDA sits behind Cloudflare-style protection intermittently; use
        # the unblock_requests session when available, else a plain one.
        if self._session is None:
            try:
                from unblock_requests import CloudflareSession
                s = CloudflareSession()
            except Exception:
                import requests
                s = requests.Session()
            s.headers.update({"User-Agent": self.user_agent, "Accept": self.accept})
            self._session = s
        return self._session

    def partitions(self) -> List[Dict[str, Any]]:
        ranges = ["[00010101 TO 20091231]"]
        ranges += [f"[{y}{m:02d}01 TO {y}{m:02d}{monthrange(y, m)[1]}]"
                   for y in range(2010, 2030) for m in range(1, 13)]
        ranges.append("[20300101 TO 99991231]")
        return [{"search": f"effective_time:{r}"} for r in ranges] + [
            {"search": "_missing_:effective_time"}]

    def get_json(self, url: str, params: Optional[Dict[str, Any]] = None) -> Any:
        self.throttle.wait()
        r = self.session().get(url, params=params, timeout=self.timeout)
        if r.status_code == 404 and _error_code(r) == "NOT_FOUND":
            return {"results": []}  # no label matches; a retry would not change it
        data = r.json() if r.status_code == 200 else super().get_json(url, params)
        records = need_list(self.name, data, "results")
        total = need_count(self.name, data, "meta.results.total")
        if total > MAX_SKIP + self.page_size:
            raise ValueError(f"[{self.name}] {total} labels for {params}: the API serves only the "
                             f"first {MAX_SKIP + self.page_size}, so the partition must be smaller")
        if len(records) < self.page_size and params["skip"] + len(records) < total:
            raise ValueError(f"[{self.name}] a short page for {params}: {len(records)} of {total} labels")
        return data

    def map_row(self, r: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """Map a label. A field that the label does not have is null."""
        need_keys(self.name, r, ["set_id", "id", "openfda"])
        openfda = r["openfda"]
        return {
            "set_id": r["set_id"],
            "id": r["id"],
            "effective_time": r.get("effective_time"),
            **{field: (openfda.get(key) or [None])[0] for field, key in _FIRST.items()},
            **{field: openfda.get(key) for field, key in _LISTS.items()},
            **{field: " ".join(r[key]) if r.get(key) else None for field, key in _SECTIONS.items()},
        }

    def fetch(self, cursor: Dict[str, int]) -> Page:
        rows, next_cursor = super().fetch(cursor)
        if next_cursor is None:
            need_seen(self, rows, ["effective_time", *_FIRST, *_LISTS, *_SECTIONS])
        return rows, next_cursor


if __name__ == "__main__":
    raise SystemExit(run_cli(OpenFDALabels))
