"""ANMAT (Argentina) drug product scraper.

Argentine Vademecum Nacional de Medicamentos — Spanish-language brand/generic
names, laboratory, concentration, form, presentation. Discovers CSV resources
via the CKAN dataset-search API on datos.salud.gob.ar, downloads and unions
every CSV resource found. This is a single bulk discover + download + parse
pass, not paginated, so it is modelled as one page: :meth:`fetch` returns
``(all_rows, None)``.

Deduplication key is the composite ``(nombre_comercial, nombre_generico,
concentracion)`` (case-insensitive), which the engine's single-field
``id_field`` dedup can't express — kept as manual in-fetch dedup exactly like
the original, with ``id_field=""`` (no engine-level dedup needed for a
single-shot harvest).

Schema per row:
  nombre_comercial, nombre_generico, laboratorio_titular, concentracion,
  forma_farmaceutica, presentacion, numero_certificado, language, source_url

Run it::

    python -m harvestkit anmat_drugs [--output DIR]
"""
from __future__ import annotations

import csv
import io
import logging
import unicodedata

from harvestkit.engine import Source, register, run_cli

from pysubstance.harvest._checks import need_rows, read_table

API_URL = (
    "https://datos.salud.gob.ar/api/3/action/package_search"
    "?q=Vademecun+Nacional+de+Medicamentos&rows=3"
)

LOG = logging.getLogger(__name__)

#: The search also finds statistics files, which have none of these.
COLUMNS = {field: field for field in (
    "nombre_comercial", "nombre_generico", "laboratorio_titular", "concentracion",
    "forma_farmaceutica", "presentacion", "numero_certificado")}


def _column(name: str) -> str:
    """One spelling for "N° CERTIFICADO" and "numero_certificado"."""
    plain = unicodedata.normalize("NFD", name.replace("\ufeff", "").strip().lower().replace("n°", "numero"))
    return "".join(c for c in plain if not unicodedata.combining(c)).replace(" ", "_")


@register
class AnmatDrugsSource(Source):
    name = "anmat_drugs"
    id_field = ""
    default_delay = 0.0

    def initial_cursor(self) -> int:
        return 0

    def fetch(self, cursor: int):
        if cursor is None:
            return [], None

        import urllib3
        import requests as _requests

        urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

        s = _requests.Session()
        s.headers["User-Agent"] = (
            "Mozilla/5.0 (X11; Linux x86_64; rv:120.0) Gecko/20100101 Firefox/120.0"
        )

        # --- 1. Discover CSV resource URLs via CKAN API ---
        r = s.get(API_URL, timeout=60, verify=False)
        r.raise_for_status()
        data = r.json()

        csv_urls = []
        results = data.get("result", {}).get("results", [])
        for pkg in results:
            for res in pkg.get("resources", []):
                fmt = res.get("format", "").upper()
                url = res.get("url", "")
                if fmt == "CSV" and url:
                    csv_urls.append(url)

        if not csv_urls:
            raise RuntimeError("[anmat] no CSV resources found in API response")

        # --- 2. Download and parse each CSV, dedup in memory ---
        seen: set = set()
        rows_out = []

        for csv_url in csv_urls:
            r2 = s.get(csv_url, timeout=120, verify=False)
            r2.raise_for_status()
            try:
                text = r2.content.decode("utf-8-sig")
            except UnicodeDecodeError:
                text = r2.content.decode("latin-1")

            # Auto-detect delimiter (semicolon or comma)
            first_line = text.split("\n", 1)[0]
            delimiter = ";" if first_line.count(";") >= first_line.count(",") else ","

            reader = csv.reader(io.StringIO(text), delimiter=delimiter)
            header = [_column(c) for c in next(reader, [])]
            if not COLUMNS.keys() & set(header):
                LOG.warning("[anmat] not a list of medicines, skipped: %s", csv_url)
                continue
            for item in read_table(self.name, header, reader, COLUMNS):
                dedup_key = tuple(item[f].lower() for f in ("nombre_comercial", "nombre_generico", "concentracion"))
                if dedup_key in seen:
                    continue
                seen.add(dedup_key)

                rows_out.append({**item, "language": "es-AR", "source_url": csv_url})

        need_rows(self.name, rows_out, "list of medicines")
        return rows_out, None


if __name__ == "__main__":
    raise SystemExit(run_cli(AnmatDrugsSource))
