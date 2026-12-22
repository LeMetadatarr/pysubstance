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

from harvestkit.engine import PartitionedJSONSource, deep_get, register, run_cli

from pysubstance.harvest._checks import need_count, need_list


#: The API refuses a larger ``skip``.
MAX_SKIP = 25_000


def _error_code(response) -> str:
    try:
        return deep_get(response.json(), "error.code") or ""
    except ValueError:  # not JSON: a proxy or a block page answered
        return ""


def _first(val) -> str:
    if isinstance(val, list):
        return val[0] if val else ""
    return val or ""


def _join(val) -> str:
    if isinstance(val, list):
        return " ".join(val)
    return val or ""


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
        openfda = r.get("openfda") or {}
        return {
            "set_id": r.get("set_id", ""),
            "id": r.get("id", ""),
            "effective_time": r.get("effective_time", ""),
            "brand_name": _first(openfda.get("brand_name")),
            "generic_name": _first(openfda.get("generic_name")),
            "manufacturer_name": _first(openfda.get("manufacturer_name")),
            "product_type": _first(openfda.get("product_type")),
            "route": openfda.get("route") or [],
            "substance_name": openfda.get("substance_name") or [],
            "application_number": openfda.get("application_number") or [],
            "rxcui": openfda.get("rxcui") or [],
            "ndc": openfda.get("package_ndc") or [],
            "spl_id": openfda.get("spl_id") or [],
            "indications_and_usage": _join(r.get("indications_and_usage")),
            "warnings": _join(r.get("warnings")),
            "boxed_warning": _join(r.get("boxed_warning")),
            "dosage_and_administration": _join(r.get("dosage_and_administration")),
            "drug_interactions": _join(r.get("drug_interactions")),
            "adverse_reactions": _join(r.get("adverse_reactions")),
            "description": _join(r.get("description")),
            "active_ingredient": _join(r.get("active_ingredient")),
            "inactive_ingredient": _join(r.get("inactive_ingredient")),
        }


if __name__ == "__main__":
    raise SystemExit(run_cli(OpenFDALabels))
