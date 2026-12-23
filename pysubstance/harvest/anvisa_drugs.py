"""ANVISA (Brazil) drug product scraper — migrated onto the engine.

Brazilian national drug registry — Portuguese-language brand names, active
ingredients, therapeutic classes. Downloads the ANVISA open-data CSV directly
(no auth). Single bulk download + parse, not offset-paginated, so it is
modelled as one page: :meth:`fetch` downloads and parses the whole CSV and
returns ``(all_rows, None)`` on cursor 0.

The original never deduplicated rows, so ``id_field`` is left empty.

Schema per row:
  tipo_produto, nome_produto, data_finalizacao, categoria_regulatoria,
  numero_registro, data_vencimento, numero_processo, classe_terapeutica,
  empresa_detentora, situacao, principio_ativo

TLS verification is disabled, matching the original's ``verify=False`` +
``urllib3.disable_warnings`` (server cert issue).

Run it::

    python -m harvestkit anvisa_drugs [--output DIR]
"""
from __future__ import annotations

import csv
import io
from typing import List

import requests

from harvestkit.engine import Page, Source, register, run_cli

from pysubstance.harvest._checks import need_rows, need_whole, read_table

CSV_URL = "https://dados.anvisa.gov.br/dados/DADOS_ABERTOS_MEDICAMENTOS.csv"

COLUMNS = {
    "tipo_produto": "TIPO_PRODUTO",
    "nome_produto": "NOME_PRODUTO",
    "data_finalizacao": "DATA_FINALIZACAO_PROCESSO",
    "categoria_regulatoria": "CATEGORIA_REGULATORIA",
    "numero_registro": "NUMERO_REGISTRO_PRODUTO",
    "data_vencimento": "DATA_VENCIMENTO_REGISTRO",
    "numero_processo": "NUMERO_PROCESSO",
    "classe_terapeutica": "CLASSE_TERAPEUTICA",
    "empresa_detentora": "EMPRESA_DETENTORA_REGISTRO",
    "situacao": "SITUACAO_REGISTRO",
    "principio_ativo": "PRINCIPIO_ATIVO",
}


@register
class AnvisaDrugsSource(Source):
    name = "anvisa_drugs"
    id_field = ""
    default_delay = 0.0

    def initial_cursor(self) -> int:
        return 0

    def fetch(self, cursor: int) -> Page:
        if cursor is None:
            return [], None

        import urllib3
        urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

        s = requests.Session()
        s.headers["User-Agent"] = (
            "Mozilla/5.0 (X11; Linux x86_64; rv:120.0) Gecko/20100101 Firefox/120.0"
        )
        r = s.get(CSV_URL, timeout=120, verify=False, stream=True)
        r.raise_for_status()

        raw = b""
        for chunk in r.iter_content(65536):
            raw += chunk
        need_whole(self.name, r)
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            text = raw.decode("latin-1")

        reader = csv.reader(io.StringIO(text), delimiter=";")
        rows: List[dict] = list(read_table(self.name, next(reader, []), reader, COLUMNS))
        need_rows(self.name, rows)
        return rows, None


if __name__ == "__main__":
    raise SystemExit(run_cli(AnvisaDrugsSource))
