"""Health Canada Drug Product Database scraper.

Bilingual (English/French) drug product catalog — the only public drug
database with systematic French brand names and Canadian-market products.

Downloads the official Health Canada bulk data extract ZIP (``allfiles.zip``,
trying several mirror URLs and falling back to an earlier file of the output
folder, then to the Wayback Machine), then
parses the flat TSV tables inside it. This is a single bulk download + parse,
not an offset-paginated listing, so it is modelled as one page: :meth:`fetch`
downloads and parses everything and returns ``(all_rows, None)``.

  https://www.canada.ca/en/health-canada/services/drugs-health-products/
  drug-products/drug-product-database/read-file-drug-product-database-data-extract.html

Schema per row:
  drug_code, drug_identification_number, brand_name, descriptor, class_name,
  company_name, number_of_ais, last_update_date, status, dosage_forms[],
  active_ingredients[]{ingredient_name, ingredient_name_f, strength,
                        strength_unit, dosage_unit}

``dosage_unit`` is the unit that the strength refers to (ML, VIAL).

Run it::

    python -m harvestkit health_canada_drugs [--output DIR]
"""
from __future__ import annotations

import csv
import io
import logging
import re
import zipfile
from collections import defaultdict
from datetime import datetime
from typing import BinaryIO, Dict, List, Tuple

from harvestkit.engine import Source, register, run_cli

from pysubstance.harvest._checks import need_forms, need_share, need_zip, read_zip

LOG = logging.getLogger(__name__)

CACHE_NAME = "_health_canada_allfiles.zip"

# Official bulk extract URLs — try in order
_ZIP_URLS = [
    # Primary
    "https://www.canada.ca/content/dam/hc-sc/documents/services/drug-product-database/allfiles.zip",
    # Legacy path
    "https://www.canada.ca/content/dam/hc-sc/migration/hc-sc/dhp-mps/alt_formats/zip/prodpharma/databasdon/dpd_data_extract.zip",
    # Direct API host
    "https://health-products.canada.ca/dpd-bdpp/api/allfiles.zip",
]

_HEADERS = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64; rv:120.0) Gecko/20100101 Firefox/120.0"}

# The tables have no header. The columns are those of the read-me page of the
# extract; the form of the values shows a changed layout.
_DATE = r"\d\d-[A-Z]{3}-\d{4}"
_CLASSES = {"Human": "Humain", "Veterinary": "Vétérinaire", "Disinfectant": "Désinfectant",
            "Radiopharmaceutical": "Radiopharmaceutique"}
_STATUS_WORDS = (
    "APPROVED", "MARKETED", "DORMANT", "CANCELLED POST MARKET", "CANCELLED PRE MARKET",
    "CANCELLED (UNRETURNED ANNUAL)", "CANCELLED (SAFETY ISSUE)", "RESTRICTED ACCESS",
    "AUTHORIZED BY INTERIM ORDER", "AUTHORIZATION BY INTERIM ORDER EXPIRED",
    "AUTHORIZATION BY INTERIM ORDER REVOKED",
)
_DRUG_COLS = [
    "drug_code", "product_categorization", "class", "drug_identification_number",
    "brand_name", "descriptor", "pediatric_flag", "accession_number", "number_of_ais",
    "last_update_date", "ai_group_no", "class_f", "brand_name_f", "descriptor_f",
]
_DRUG_FORMS = {
    0: r"\d+", 1: r"|.*[A-Z]{2}.*", 2: "|".join(_CLASSES), 3: r"\d{8}", 4: r".+", 6: r"Y|N",
    7: r"|[A-Z]?\d+", 8: r"\d+", 9: _DATE, 10: r"\d{10}", 11: "|".join(_CLASSES.values()),
}
_ING_COLS = [
    "drug_code", "active_ingredient_code", "ingredient", "ingredient_supplied_ind",
    "strength", "strength_unit", "strength_type", "dosage_value", "base", "dosage_unit",
    "notes", "ingredient_f", "strength_unit_f", "strength_type_f", "dosage_unit_f",
]
_ING_FORMS = {
    0: r"\d+", 1: r"\d+", 2: r".*[A-Za-z].*", 3: r"[A-Z]", 4: r"|[<>]?[\d., ]+",
    5: r".*\D.*", 7: r"|[\d., ]+", 8: r"Y|N", 11: r".+",
}
_COMPANY_COLS = [
    "drug_code", "mfr_code", "company_code", "company_name", "company_type",
    "address_mailing_flag", "address_billing_flag", "address_notification_flag", "address_other",
    "suite_number", "street_name", "city_name", "province", "country", "postal_code",
    "post_office_box", "province_f", "country_f",
]
_COMPANY_FORMS = {0: r"\d+", 2: r"\d+", 3: r".*\D.*", 4: r"[A-Z_ ]+", 5: r"|Y|N", 6: r"|Y|N", 7: r"|Y|N"}
_FORM_COLS = ["drug_code", "pharm_form_code", "pharmaceutical_form", "pharmaceutical_form_f"]
_FORM_FORMS = {0: r"\d+", 1: r"\d+", 2: r".*[A-Za-z].*"}
_STATUS_COLS = [
    "drug_code", "current_status_flag", "status", "history_date", "status_f", "lot_number",
    "expiration_date",
]
_STATUS_FORMS = {0: r"\d+", 1: r"Y|N", 2: "|".join(map(re.escape, _STATUS_WORDS)), 3: _DATE}


def _get(url: str) -> bytes:
    import requests

    session = requests.Session()
    session.headers.update(_HEADERS)
    r = session.get(url, timeout=(30, 300))
    r.raise_for_status()
    return need_zip("health_canada_drugs", r.content)


def _from_site() -> Tuple[str, bytes]:
    """Return the first address that has the extract, and the extract."""
    import requests

    for url in _ZIP_URLS:
        try:
            return url, _get(url)
        except (requests.RequestException, ValueError) as exc:
            LOG.warning("[health_canada] %s failed: %s", url, exc)
    raise ValueError("[health_canada_drugs] no address of the site gives the extract")


def _from_archive() -> bytes:
    """Return the latest copy of the Wayback Machine."""
    import requests

    session = requests.Session()
    session.headers.update(_HEADERS)
    try:
        r = session.get("http://web.archive.org/cdx/search/cdx", params={
            "url": "www.canada.ca/content/dam/hc-sc/documents/services/drug-product-database/allfiles.zip",
            "output": "json", "limit": -1, "fl": "timestamp,original",
            "filter": "statuscode:200", "from": "20230101",
        }, timeout=20)
        r.raise_for_status()
        timestamp, original = r.json()[1]
        data = _get(f"https://web.archive.org/web/{timestamp}if_/{original}")
        LOG.warning("[health_canada] the official site failed; the data is the "
                    "Wayback Machine copy of %s", timestamp)
        return data
    except (requests.RequestException, ValueError, LookupError, TypeError) as exc:
        LOG.warning("[health_canada] the Wayback Machine failed: %s", exc)

    raise RuntimeError(
        "Cannot reach Health Canada DPD. The site may be geo-blocking this IP. "
        "Download allfiles.zip manually from "
        "https://www.canada.ca/en/health-canada/services/drugs-health-products/"
        "drug-products/drug-product-database/read-file-drug-product-database-data-extract.html "
        f"and place it in the output folder as {CACHE_NAME}"
    )


def _read_table(zf: zipfile.ZipFile, name: str, columns: List[str], forms: Dict[int, str]) -> List[Dict[str, str]]:
    if name not in zf.namelist():
        raise ValueError(f"[health_canada_drugs] the extract has no {name}")
    reader = csv.reader(io.StringIO(zf.read(name).decode("utf-8-sig")))
    rows = need_forms("health_canada_drugs", name, (r for r in reader if r), len(columns), forms)
    return [dict(zip(columns, row)) for row in rows]


def _read_extract(file: BinaryIO) -> List[dict]:
    with zipfile.ZipFile(file) as zf:
        drugs = _read_table(zf, "drug.txt", _DRUG_COLS, _DRUG_FORMS)
        ingredients = _read_table(zf, "ingred.txt", _ING_COLS, _ING_FORMS)
        companies = _read_table(zf, "comp.txt", _COMPANY_COLS, _COMPANY_FORMS)
        forms = _read_table(zf, "form.txt", _FORM_COLS, _FORM_FORMS)
        statuses = _read_table(zf, "status.txt", _STATUS_COLS, _STATUS_FORMS)
    need_share("health_canada_drugs", drugs, lambda r: _CLASSES[r["class"]] == r["class_f"], 1, "one class in two languages")
    need_share("health_canada_drugs", ingredients, lambda r: r["ingredient"].isupper(), 0.95, "an ingredient in upper case")
    need_share("health_canada_drugs", ingredients, lambda r: r["strength_unit"] == r["strength_unit_f"], 0.8,
               "one strength unit in two languages")
    need_share("health_canada_drugs", ingredients, lambda r: bool(r["dosage_unit"]) == bool(r["dosage_unit_f"]), 0.95,
               "a dosage unit in two languages")

    ing_index: Dict[str, List[dict]] = defaultdict(list)
    for row in ingredients:
        ing_index[row["drug_code"]].append({
            "ingredient_name": row["ingredient"],
            "ingredient_name_f": row["ingredient_f"],
            "strength": row["strength"],
            "strength_unit": row["strength_unit"],
            "dosage_unit": row["dosage_unit"],
        })
    need_share("health_canada_drugs", drugs, lambda r: int(r["number_of_ais"]) == len(ing_index[r["drug_code"]]), 0.99,
               "as many ingredients as they announce")
    owner = {r["drug_code"]: r["company_name"] for r in companies if r["company_type"].replace("_", " ") == "DIN OWNER"}
    status = {r["drug_code"]: r["status"] for r in statuses if r["current_status_flag"] == "Y"}
    need_share("health_canada_drugs", forms, lambda r: r["pharmaceutical_form"].isupper(), 0.95, "a form in upper case")
    form_index: Dict[str, List[str]] = defaultdict(list)
    for row in forms:
        form_index[row["drug_code"]].append(row["pharmaceutical_form"])
    for what, index in (("a DIN owner", owner), ("a current status", status), ("a form", form_index)):
        need_share("health_canada_drugs", drugs, lambda r: r["drug_code"] in index, 0.99, what)

    return [{
        "drug_code": row["drug_code"],
        "drug_identification_number": row["drug_identification_number"],
        "brand_name": row["brand_name"],
        "descriptor": row["descriptor"],
        "class_name": row["class"],
        "company_name": owner.get(row["drug_code"]),
        "number_of_ais": row["number_of_ais"],
        "last_update_date": row["last_update_date"],
        "status": status.get(row["drug_code"]),
        "dosage_forms": form_index.get(row["drug_code"], []),
        "active_ingredients": ing_index[row["drug_code"]],
    } for row in drugs]


def _newest(rows: List[dict]) -> datetime:
    """The date of the last change in an extract."""
    return max(datetime.strptime(row["last_update_date"], "%d-%b-%Y") for row in rows)


@register
class HealthCanadaDrugsSource(Source):
    name = "health_canada_drugs"
    id_field = "drug_code"
    default_delay = 0.0

    def initial_cursor(self) -> int:
        return 0


    def fetch(self, cursor: int):
        if cursor is None:
            return [], None

        output_dir = getattr(self, "_output_dir", None)
        if output_dir is None:
            from harvestkit.checkpoint import default_output_dir
            output_dir = default_output_dir()
        output_dir.mkdir(parents=True, exist_ok=True)

        address = ""

        def download() -> bytes:
            nonlocal address
            address, data = _from_site()
            return data

        def is_older(rows: List[dict], saved: List[dict]) -> bool:
            return address != _ZIP_URLS[0] and _newest(rows) < _newest(saved)

        return read_zip(self.name, output_dir / CACHE_NAME, download, _read_extract, _from_archive, is_older), None


if __name__ == "__main__":
    raise SystemExit(run_cli(HealthCanadaDrugsSource))
