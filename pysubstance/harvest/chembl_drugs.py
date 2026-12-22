"""ChEMBL molecule synonym scraper.

Fetches all ChEMBL molecules that have synonyms and extracts their typed name
variants — the most comprehensive international drug name database available
without authentication.

Synonym types captured: INN, INN_SPANISH, INN_FRENCH, USAN, BAN, JAN, ATC,
TRADE_NAME, RESEARCH_CODE, OTHER / MERCK_INDEX / ...

Schema per row:
  chembl_id, pref_name, max_phase, molecule_type, first_approval,
  atc_classifications[], usan_stem, usan_stem_definition, oral, parenteral,
  topical, withdrawn_flag, black_box_warning,
  synonyms[]{name, syn_type, language}, pubchem_cid, inchi, canonical_smiles

A flag that ChEMBL does not give (``oral``, ``withdrawn_flag``,
``black_box_warning`` and the others) is null, never false.

The end signal is ChEMBL's own ``page_meta.total_count`` rather than a
short-page check, so :meth:`fetch` is overridden directly to match exactly.

Run it::

    python -m harvestkit chembl_drugs [--output DIR] [--delay SECS]
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from harvestkit.engine import PaginatedJSONSource, register, run_cli

from pysubstance.harvest._checks import need_count, need_keys, need_list

BASE = "https://www.ebi.ac.uk/chembl/api/data/molecule.json"
PAGE = 100

_SYN_LANGUAGE = {
    "INN": "en",
    "INN_SPANISH": "es",
    "INN_FRENCH": "fr",
    "INN_GERMAN": "de",
    "INN_LATIN": "la",
    "INN_PORTUGUESE": "pt",
    "INN_JAPANESE": "ja",
    "JAN": "ja",
    "USAN": "en",
    "BAN": "en",
    "ATC": "en",
    "TRADE_NAME": "",
    "OTHER": "",
    "RESEARCH_CODE": "",
}


#: The API sends every key in each record, with null for an unknown value.
_KEYS = ("molecule_chembl_id", "pref_name", "max_phase", "molecule_type", "first_approval",
         "atc_classifications", "usan_stem", "usan_stem_definition", "oral", "parenteral", "topical",
         "withdrawn_flag", "black_box_warning", "molecule_structures", "molecule_synonyms",
         "cross_references")


def _syn_language(syn_type: str) -> str:
    """Infer language from syn_type."""
    return _SYN_LANGUAGE.get(syn_type, "")


def _pubchem_cid(cross_refs: list) -> Optional[int]:
    for ref in cross_refs:
        if ref.get("xref_src") == "PubChem":
            try:
                return int(ref.get("xref_id", 0))
            except (ValueError, TypeError):
                pass
    return None


@register
class ChemblDrugsSource(PaginatedJSONSource):
    name = "chembl_drugs"
    id_field = "chembl_id"
    default_delay = 0.3

    base = BASE
    results_key = "molecules"
    page_size = PAGE
    accept = "application/json"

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
                "Accept": self.accept,
            })
            self._session = s
        return self._session

    def initial_cursor(self) -> int:
        return 0

    def _get_page(self, offset: int) -> dict:
        self.throttle.wait()
        params = {
            "molecule_synonyms__isnull": "false",
            "limit": PAGE,
            "offset": offset,
        }
        r = self.session().get(self.base, params=params, timeout=30)
        r.raise_for_status()
        return r.json()

    def map_row(self, mol: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        need_keys(self.name, mol, _KEYS)
        if mol["molecule_structures"]:
            need_keys(self.name, mol["molecule_structures"], ["standard_inchi", "canonical_smiles"])
        for synonym in mol["molecule_synonyms"]:
            need_keys(self.name, synonym, ["synonyms", "syn_type"])
        for reference in mol["cross_references"]:
            need_keys(self.name, reference, ["xref_src", "xref_id"])
        structs = mol.get("molecule_structures") or {}
        syns = mol.get("molecule_synonyms") or []
        cross_refs = mol.get("cross_references") or []
        return {
            "chembl_id": mol.get("molecule_chembl_id", ""),
            "pref_name": mol.get("pref_name", "") or "",
            "max_phase": mol.get("max_phase"),
            "molecule_type": mol.get("molecule_type", ""),
            "first_approval": mol.get("first_approval"),
            "atc_classifications": mol.get("atc_classifications") or [],
            "usan_stem": mol.get("usan_stem") or "",
            "usan_stem_definition": mol.get("usan_stem_definition") or "",
            "oral": mol.get("oral"),
            "parenteral": mol.get("parenteral"),
            "topical": mol.get("topical"),
            "withdrawn_flag": mol.get("withdrawn_flag"),
            "black_box_warning": mol.get("black_box_warning"),
            "synonyms": [
                {
                    "name": s.get("synonyms", ""),
                    "syn_type": s.get("syn_type", ""),
                    "language": _syn_language(s.get("syn_type", "")),
                }
                for s in syns if s.get("synonyms")
            ],
            "pubchem_cid": _pubchem_cid(cross_refs),
            "inchi": structs.get("standard_inchi", ""),
            "canonical_smiles": structs.get("canonical_smiles", ""),
        }

    def fetch(self, cursor: int):
        offset = int(cursor or 0)
        data = self._get_page(offset)
        molecules: List[Dict[str, Any]] = need_list(self.name, data, "molecules")
        page_total = need_count(self.name, data, "page_meta.total_count")
        if not molecules:
            if offset < page_total or not page_total:
                raise ValueError(f"[{self.name}] an empty page at {offset} of {page_total} molecules")
            return [], None

        rows = [self.map_row(m) for m in molecules]

        next_offset = offset + len(molecules)
        next_cursor = None if next_offset >= page_total else next_offset
        return rows, next_cursor


if __name__ == "__main__":
    raise SystemExit(run_cli(ChemblDrugsSource))
