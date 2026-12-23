"""FDA NDC (National Drug Code) directory scraper — migrated onto the engine.

136k+ registered drug products with brand name, generic name, active
ingredients, strength, dosage form, route, and packaging descriptions.
Downloads the bulk ZIP (no rate limits) to
``{output_dir}/_fda_ndc.zip``, and parses the tab-delimited ``product.txt``
inside it. Single bulk download + parse, so it is modelled as one page:
:meth:`fetch` downloads and parses the whole file and returns
``(all_rows, None)`` on cursor 0.

The original never deduplicated rows, so ``id_field`` is left empty.

Schema per row:
  product_ndc, generic_name, brand_name, brand_name_suffix, labeler_name,
  product_type, dosage_form, route[], marketing_category,
  application_number, substance_name, active_numerator_strength,
  active_ingred_unit, pharm_classes, deaschedule, marketing_start_date,
  marketing_end_date, listing_record_certified_through

Run it::

    python -m harvestkit fda_ndc [--output DIR]
"""
from __future__ import annotations

import zipfile
from typing import BinaryIO, List

from harvestkit.engine import Page, Source, register, run_cli

from pysubstance.harvest._checks import need_rows, read_table, read_zip

ZIP_URL = "https://www.accessdata.fda.gov/cder/ndctext.zip"
PRODUCT_FILE = "product.txt"


COLUMNS = {
    "product_ndc": "PRODUCTNDC",
    "generic_name": "NONPROPRIETARYNAME",
    "brand_name": "PROPRIETARYNAME",
    "brand_name_suffix": "PROPRIETARYNAMESUFFIX",
    "labeler_name": "LABELERNAME",
    "product_type": "PRODUCTTYPENAME",
    "dosage_form": "DOSAGEFORMNAME",
    "route": "ROUTENAME",
    "marketing_category": "MARKETINGCATEGORYNAME",
    "application_number": "APPLICATIONNUMBER",
    "substance_name": "SUBSTANCENAME",
    "active_numerator_strength": "ACTIVE_NUMERATOR_STRENGTH",
    "active_ingred_unit": "ACTIVE_INGRED_UNIT",
    "pharm_classes": "PHARM_CLASSES",
    "deaschedule": "DEASCHEDULE",
    "marketing_start_date": "STARTMARKETINGDATE",
    "marketing_end_date": "ENDMARKETINGDATE",
    "listing_record_certified_through": "LISTING_RECORD_CERTIFIED_THROUGH",
}


def _parse_products(text: str) -> List[dict]:
    header, *lines = [line.split("\t") for line in text.splitlines()] or [[]]
    return [{**row, "route": [row["route"]] if row["route"] else []}
            for row in read_table("fda_ndc", header, lines, COLUMNS)]


def _read_extract(file: BinaryIO) -> List[dict]:
    with zipfile.ZipFile(file) as z:
        if PRODUCT_FILE not in z.namelist():
            raise ValueError(f"[fda_ndc] the extract has no {PRODUCT_FILE}")
        rows = _parse_products(z.read(PRODUCT_FILE).decode("utf-8", errors="replace"))
    need_rows("fda_ndc", rows)
    return rows


@register
class FdaNdcSource(Source):
    name = "fda_ndc"
    id_field = ""
    default_delay = 0.0

    def initial_cursor(self) -> int:
        return 0

    def fetch(self, cursor: int) -> Page:
        if cursor is None:
            return [], None

        import requests

        output_dir = self._output_dir
        output_dir.mkdir(parents=True, exist_ok=True)

        def download() -> bytes:
            s = requests.Session()
            s.headers["User-Agent"] = "Mozilla/5.0"
            r = s.get(ZIP_URL, timeout=120)
            r.raise_for_status()
            return r.content

        return read_zip(self.name, output_dir / "_fda_ndc.zip", download, _read_extract), None


if __name__ == "__main__":
    raise SystemExit(run_cli(FdaNdcSource))
