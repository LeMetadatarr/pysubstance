"""ANSM (France) drug specialities scraper — migrated onto the engine.

Downloads two tab-separated files from the French public drug database
(base-donnees-publique.medicaments.gouv.fr): the composition file (substance
list per CIS code) and the speciality list, joins them on CIS code, and
emits one row per speciality with a nested substance list.

Single bulk download + parse, not offset-paginated, so it is modelled as one
page: :meth:`fetch` downloads and parses both files and returns
``(all_rows, None)`` on cursor 0, mirroring ``who_atc``/``titck_drugs``.

The original never deduplicated rows (each CIS code appears once in the
speciality file), so ``id_field`` is left empty — matching the engine's "no
identity, keep everything" behaviour.

Schema per row:
  cis_code, specialite_name, dosage_form, route, status,
  commercialisation_status, holders, substances[]{code, name, dosage},
  language, source

TLS verification is disabled, matching the original's ``verify=False`` +
``urllib3.disable_warnings``.

Run it::

    python -m harvestkit ansm_drugs [--output DIR]
"""
from __future__ import annotations

import csv
import io
import re
from collections import defaultdict
from typing import Dict, Iterator, List

import requests

from harvestkit.engine import Page, Source, register, run_cli

from pysubstance.harvest._checks import need_forms, need_rows, need_share

SPECIALITES_URL = (
    "https://base-donnees-publique.medicaments.gouv.fr/download/file/CIS_bdpm.txt"
)
COMPO_URL = (
    "https://base-donnees-publique.medicaments.gouv.fr/download/file/CIS_COMPO_bdpm.txt"
)


# The two files have no header, so the form of the values shows a changed layout.
_LOWER = r"[^A-ZÀ-ÖØ-Þ]*"  # the pharmaceutical forms
_UPPER = r"[^a-zß-öø-ÿ]+"  # the substances and the companies
_SPECIALITY = {
    0: r"\d{8}",
    1: r".+",
    4: r"Autorisation (active|abrogée|archivée|retirée|suspendue)",
    5: r"(Procédure|Enreg|Autorisation d'importation)\b.*",
    6: r"(Non commercialisée|Commercialisée)",
    7: r"\d\d/\d\d/\d{4}|",
    11: r"Oui|Non",
}
_COMPOSITION = {0: r"\d{8}", 2: r"\d{5}", 3: r".+", 6: r"SA|FT", 7: r"\d+"}
_ROUTES = {
    "orale", "intraveineuse", "cutanée", "sublinguale", "sous-cutanée", "intramusculaire",
    "ophtalmique", "inhalée", "voie buccale autre", "transdermique", "voie extracorporelle autre",
    "rectale", "nasale", "péridurale", "vaginale", "intrathécale", "infiltration",
}


def _table(text: str) -> Iterator[List[str]]:
    return (row for row in csv.reader(io.StringIO(text), delimiter="\t") if row)


def _compositions(text: str) -> List[List[str]]:
    rows = need_forms("ansm_drugs", "CIS_COMPO_bdpm.txt", _table(text), 8, _COMPOSITION)
    for test, what in (
            (lambda r: re.fullmatch(_LOWER, r[1]), "a pharmaceutical form in column 2"),
            (lambda r: re.fullmatch(_UPPER, r[3]), "a substance in column 4")):
        need_share("ansm_drugs", rows, test, 0.95, what)
    need_share("ansm_drugs", [r for r in rows if r[4] and r[5]],
               lambda r: r[4][0].isdigit() or not r[5][0].isdigit(), 0.8, "a dosage in column 5")
    need_share("ansm_drugs", [r for r in rows if r[4]], lambda r: re.search(r"\d", r[4]), 0.8,
               "a dosage in column 5")
    return rows


def _specialities(text: str) -> List[List[str]]:
    rows = need_forms("ansm_drugs", "CIS_bdpm.txt", _table(text), 12, _SPECIALITY)
    for test, share, what in (
            (lambda r: r[2] and r[2] in r[1].lower(), 0.5, "their pharmaceutical form in the name"),
            (lambda r: re.fullmatch(_LOWER, r[2]), 0.95, "a pharmaceutical form in column 3"),
            (lambda r: _ROUTES.intersection(r[3].split(";")), 0.9, "a known route in column 4"),
            (lambda r: re.fullmatch(_UPPER, r[10]), 0.95, "a company in column 11")):
        need_share("ansm_drugs", rows, test, share, what)
    return rows


def _download(session, url: str) -> str:
    """Download URL, return decoded text (UTF-8 then latin-1 fallback)."""
    r = session.get(url, timeout=120, verify=False)
    r.raise_for_status()
    raw = r.content
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("latin-1")


@register
class AnsmDrugsSource(Source):
    name = "ansm_drugs"
    id_field = ""
    default_delay = 0.0

    def initial_cursor(self) -> int:
        return 0

    def fetch(self, cursor: int) -> Page:
        if cursor is None:
            return [], None

        import urllib3
        urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

        session = requests.Session()
        session.headers["User-Agent"] = (
            "Mozilla/5.0 (X11; Linux x86_64; rv:120.0) Gecko/20100101 Firefox/120.0"
        )

        # Phase 1: composition file — build substance lookup by CIS code.
        compo = _compositions(_download(session, COMPO_URL))
        substances: Dict[str, List[dict]] = defaultdict(list)
        for row in compo:
            # A salt ("SA") and its active part ("FT") are one substance with one link number.
            substances[row[0]].append({"code": row[2], "name": row[3], "dosage": row[4],
                                       "nature": row[6], "link": row[7]})

        # Phase 2: speciality list.
        rows: List[dict] = [{
            "cis_code": row[0],
            "specialite_name": row[1],
            "dosage_form": row[2],
            "route": row[3],
            "status": row[4],
            "commercialisation_status": row[6],
            "holders": row[10],
            "substances": substances.get(row[0], []),
            "language": "fr",
            "source": "ansm",
        } for row in _specialities(_download(session, SPECIALITES_URL))]

        need_rows(self.name, rows)
        return rows, None


if __name__ == "__main__":
    raise SystemExit(run_cli(AnsmDrugsSource))
