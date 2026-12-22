"""Every source against a good answer and against answers that must stop the run.

The bodies are cut from the live answers of the sources or keep their shape.
Nothing reaches the network.
"""
import io
import json
import sys
import zipfile

import openpyxl
import pytest
import requests

import pysubstance.harvest  # noqa: F401  registers the sources
from harvestkit.engine import all_sources

HTML = "<html><head><title>Just a moment...</title></head><body>Please wait</body></html>"
#: What a source may raise. A KeyError or AttributeError would be an accident.
STOPS = (ValueError, RuntimeError, requests.RequestException)


def xlsx(rows, sheet="Sheet1"):
    def build(edit):
        wb = openpyxl.Workbook()
        wb.active.title = sheet
        for row in rows:
            wb.active.append([edit(c) if isinstance(c, str) else c for c in row])
        buf = io.BytesIO()
        wb.save(buf)
        return buf.getvalue()
    return build


def zipped(files):
    def build(edit):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            for name, text in files.items():
                zf.writestr(name, edit(text))
        return buf.getvalue()
    return build


def js(data):
    return json.dumps(data, ensure_ascii=False)


def quoted(n, **cells):
    row = [cells.get(f"c{i}", "") for i in range(n)]
    return ",".join(f'"{c}"' for c in row) + "\n"


KEGG = "ENTRY       D00001                      Drug\nNAME        Water (JP19/USP)\nFORMULA     H2O\n///\n"
ATC_L1 = '<a href="./?code=A">ALIMENTARY TRACT</a><a href="./?code=A01">STOMATOLOGICALS</a>'
ATC_L2 = ATC_L1 + '<a href="./?code=A01A">STOMATOLOGICAL PREPARATIONS</a>'
ATC_L3 = ATC_L2 + '<a href="./?code=A01AA">Caries prophylactic agents</a>'
ATC_L4 = ATC_L3 + ('<a href="./?code=A01AA01">sodium fluoride</a><table><tr><td>ATC code</td><td>Name</td>'
                   "<td>DDD</td><td>U</td></tr><tr><td>A01AA01</td><td>sodium fluoride</td><td>1.1</td>"
                   "<td>mg</td></tr></table>")
PMDA = ("<table><tr><th>Brand Name</th><th>Non-proprietary Name</th><th>Approved In</th></tr>"
        "<tr><td>Abilify</td><td>aripiprazole</td><td>January 2006</td></tr></table>")
GRLS_FORM = '<form><input name="__VIEWSTATE" value="x"></form>'
GRLS = GRLS_FORM + ("<table><tr><th>Номер регистрации</th><th>Торговое наименование</th></tr>"
                    "<tr><td>П N011</td><td>Аспирин</td></tr></table>")

# name: (cursor, [(part of the URL, body)], (text, its replacement in a changed layout),
#        a value of the first row)
SOURCES = {
    "aemps_drugs": (1, [("cima", js({"totalFilas": 1, "tamanioPagina": 200, "resultados": [
        {"nregistro": "42991"}]}))], ("totalFilas", "filas"), ("nregistro", "42991")),
    "anmat_drugs": (0, [("package_search", js({"result": {"results": [{"resources": [
        {"format": "CSV", "url": "https://x/a.csv"}]}]}})),
        ("a.csv", '"LABORATORIO TITULAR","N° CERTIFICADO","NOMBRE COMERCIAL","NOMBRE GENERICO","CONCENTRACIÓN"\n'
                  '"KLONAL S.R.L.",41042,"IBUPROFENO KLONAL","IBUPROFENO","2%"\n')],
        ("NOMBRE GENERICO", "DROGA"), ("numero_certificado", "41042")),
    "ansm_drugs": (0, [("COMPO", "61266250\tpommade\t00001\tRÉTINOL\t1 g\n"),
                       ("CIS_bdpm", "61266250\tA 313, pommade\tpommade\tcutanée\tAutorisation active\tPN\t"
                                    "Commercialisée\t12/03/1998\t\t\tPHARMA DEVELOPPEMENT\tNon\n")],
                   ("61266250", "CIS-61266250"), ("status", "Autorisation active")),
    "anvisa_drugs": (0, [("anvisa", "NOME_PRODUTO;NUMERO_REGISTRO_PRODUTO;SITUACAO_REGISTRO;PRINCIPIO_ATIVO\n"
                                    "DOPAMINA;172870153;Inativo;cloridrato de dopamina\n")],
                     ("SITUACAO_REGISTRO", "SITUACAO"), ("situacao", "Inativo")),
    "cbg_drugs": (0, [("metadata.csv", "REGISTRATIENUMMER|PRODUCTNAAM|ATC|WERKZAMESTOFFEN\n126327|Digoxine|C01AA05|DIGOXINE\n")],
                  ("PRODUCTNAAM", "NAAM"), ("atc", "C01AA05")),
    "chembl_drugs": (0, [("chembl", js({"page_meta": {"total_count": 1}, "molecules": [
        {"molecule_chembl_id": "CHEMBL2", "withdrawn_flag": True}]}))],
        ("total_count", "count"), ("withdrawn_flag", True)),
    "codifa_drugs": (0, [("/farmaci/a/x", "<dl><dt>ATC</dt><dd>N02BA01</dd></dl>"),
                         ("/farmaci/a", '<a href="/farmaci/a/x">Aspirina</a>')],
                     ("<dt>ATC</dt>", "<dt>Codice</dt>"), ("atc", "N02BA01")),
    "dailymed_names": ({"stage": "names", "page": 1}, [("drugnames", js(
        {"data": [{"name_type": "B", "drug_name": "Tylenol"}], "metadata": {"total_pages": 2}}))],
        ("total_pages", "pages"), ("drug_name", "Tylenol")),
    "drugbank_open": (0, [("drugbank", "DrugBank ID,Name\nDB00001,Lepirudin\n")],
                      ("DrugBank ID", "ID"), ("name", "Lepirudin")),
    "ema_epar": (0, [("ema.europa", xlsx([
        ["Content type:", "Medicine"], [None],
        ["Category", "Name of medicine", "Medicine status",
         "International non-proprietary name (INN) / common name", "Active substance",
         "Refusal of marketing authorisation date", "Marketing authorisation date"],
        ["Human", "Zyntabac", "Withdrawn", "bupropion", "bupropion", None, "01/02/2010"]]))],
        ("Medicine status", "State"), ("authorisation_status", "Withdrawn")),
    "fass_drugs": (0, [("fass", '<h3>Alvedon</h3><ul><li><a href="/product/19770623000036">Tablett</a></li></ul>')],
                   ("/product/", "/p/"), ("npl_id", "19770623000036")),
    "fda_ndc": (0, [("ndctext", zipped({"product.txt":
        "PRODUCTNDC\tNONPROPRIETARYNAME\tPROPRIETARYNAME\tSUBSTANCENAME\tSTARTMARKETINGDATE\tENDMARKETINGDATE\n"
        "0002-0152\ttirzepatide\tZepbound\tTIRZEPATIDE\t20240328\t20270101\n"}))],
        ("ENDMARKETINGDATE", "ENDDATE"), ("marketing_end_date", "20270101")),
    "fda_orange_book": (0, [("76860", zipped({"products.txt":
        "Ingredient~DF;Route~Trade_Name~Applicant~Strength~Appl_Type~Appl_No~Product_No~TE_Code~"
        "Approval_Date~RLD~RS~Type~Applicant_Full_Name\n"
        "BUDESONIDE~AEROSOL, FOAM;RECTAL~UCERIS~SALIX~2MG~N~205613~001~AB~Oct 7, 2014~Yes~No~DISCN~SALIX INC\n"}))],
        ("RLD~RS~Type", "Type~RLD~RS"), ("drug_type", "DISCN")),
    "grls_drugs": (0, [("grls", GRLS)], ("<table>", "<div>"), ("trade_name", "Аспирин")),
    "health_canada_drugs": (0, [("canada.ca", zipped({
        "drug.txt": quoted(22, c0="1", c4="TYLENOL"), "ingred.txt": quoted(15, c0="1", c2="ACETAMINOPHEN"),
        "status.txt": quoted(5, c0="1", c1="Y", c2="CANCELLED POST MARKET", c3="02-JAN-2020")
                      + quoted(5, c0="1", c1="N", c2="MARKETED", c3="01-JAN-1990"),
        "padding": "x" * 100_000}))],
        ("CANCELLED", ""), ("status", "CANCELLED POST MARKET")),
    "isp_drugs": (0, [("datos.gob.cl", "N° Registro;Nombre Producto;Razon Social Titular;Condicion Venta\nB-1;FLUAD;NOVARTIS;Directa\n")],
                  ("Nombre Producto", "Producto"), ("nombre_producto", "FLUAD")),
    "kegg_drugs": (0, [("list/drug", "D00001\tWater (JP19/USP)\n"), ("get/", KEGG)],
                   ("ENTRY ", "ID    "), ("formula", "H2O")),
    "openfda_labels": ({"part": 5, "skip": 0}, [("label.json", js(
        {"meta": {"results": {"total": 1}}, "results": [{"set_id": "s1", "boxed_warning": ["Danger"]}]}))],
        ('"results": [', '"labels": ['), ("boxed_warning", "Danger")),
    "pharmac_drugs": (0, [("pharmac", xlsx([[None], [None],
        ["Chemical", "Presentation", "Brand", "Pharmacode", "NZMT CTPP ID", "Price", "Subsidy",
         "Alternate", "Per", "Fully subsidised"],
        ["Abacavir", "Tab 300 mg", "Ziagen", "378038", "5", "180", "180", "180", "60 tab", "Yes"]],
        "Community Medicines"))], ("Subsidy", "Fee"), ("brand", "Ziagen")),
    "pmda_drugs": (1, [("pmda", PMDA)], ("Brand Name", "Product"), ("brand_name", "Abilify")),
    "pubchem_compounds": (0, [
        ("esearch", js({"esearchresult": {"count": "1", "idlist": ["2244"]}})),
        ("/property/", js({"PropertyTable": {"Properties": [{"CID": 2244, "ConnectivitySMILES": "CC(=O)O"}]}})),
        ("/synonyms/", js({"InformationList": {"Information": [{"CID": 2244, "Synonym": ["aspirin"]}]}}))],
        ("Properties", "Rows"), ("canonical_smiles", "CC(=O)O")),
    "rxnorm_drugs": (0, [
        ("allconcepts", js({"minConceptGroup": {"minConcept": [{"rxcui": "1191", "name": "aspirin", "tty": "IN"}]}})),
        ("property.json", js({"propConceptGroup": {"propConcept": [{"propValue": "N02BA01"}]}}))],
        ("propConceptGroup", "group"), ("atc_codes", ["N02BA01"])),
    "swissmedic_drugs": (0, [("listen_neu", '<a href="/dam/zugelassene_arzneimittel_ham.xlsx">x</a>'),
                             (".xlsx", xlsx([[None]] * 7 + [[1, None, "Aspirin", "Bayer", "x", None, "D", None]]))],
                         ("Aspirin", ""), ("bezeichnung", "Aspirin")),
    "titck_drugs": (0, [("dinamikmodul", '<a href="https://x/list.xlsx">x</a>'), ("list.xlsx", xlsx([[None], [None],
        ["İlaç Adı", "Barkod", "ATC Kodu", "ATC Adı", "Firma Adı", "Reçete Türü", "Durumu"],
        ["PAROL", "869", "N02BE01", "paracetamol", "ATABAY", "Normal", "Aktif"]]))],
        ("Durumu", "Durum"), ("ilac_adi", "PAROL")),
    "who_atc": (0, [("code=A01AA", ATC_L4), ("code=A01A", ATC_L3), ("code=A01", ATC_L2), ("code=A", ATC_L1),
                    ("atc_ddd_index", ATC_L1)],
                ("ATC code</td><td>Name</td><td>DDD", "Code</td><td>Name</td><td>Dose"), ("ddd", "1.1")),
    "who_inn": ({"type_idx": 0, "skip": 0}, [("ncats", js({"total": 1, "content": [{"_approvalIDDisplay": "R16"}]}))],
                ("content", "items"), ("unii", "R16")),
}

#: These try another mirror when one fails, so only a failure of all stops them.
MIRRORS = {"health_canada_drugs"}


class Net:
    """Answers from ``routes``; request number ``bad_at`` (or all) gets ``bad``."""

    def __init__(self, routes, edit=lambda text: text):
        self.routes, self.edit = routes, edit
        self.urls, self.bad, self.bad_at = [], None, None

    def answer(self, url, params):
        full = requests.Request("GET", url, params=params).prepare().url
        self.urls.append(full)
        status, body = 200, None
        if self.bad and self.bad_at in (None, len(self.urls)):
            status, body = self.bad
        else:
            for part, found in self.routes:
                if part in full:
                    body = found
                    break
            assert body is not None, f"no route for {full}"
        if callable(body):
            body = body(self.edit)
        elif status == 200:
            body = self.edit(body)
        resp = requests.Response()
        resp.status_code, resp.url = status, full
        resp.raw = io.BytesIO(body.encode() if isinstance(body, str) else body)
        resp.encoding = "utf-8"
        resp.headers["content-type"] = "text/html" if body == HTML.encode() or body == HTML else "x"
        return resp


@pytest.fixture
def make(monkeypatch, tmp_path):
    def build(name, routes, edit=lambda text: text):
        net = Net(routes, edit)

        class Session(requests.Session):
            def request(self, method, url, params=None, **kwargs):
                return net.answer(url, params)

        monkeypatch.setitem(sys.modules, "unblock_requests", None)
        monkeypatch.setattr(requests, "Session", Session)
        monkeypatch.setattr(requests, "get", lambda url, params=None, **kw: net.answer(url, params))
        src = all_sources()[name](delay=0)
        src.backoff_base = 0
        src._output_dir = tmp_path
        return src, net
    return build


def test_the_table_has_every_source():
    assert set(SOURCES) == {n for n, c in all_sources().items() if c.__module__.startswith("pysubstance.")}


@pytest.mark.parametrize("name", SOURCES)
def test_good_answer(make, name):
    cursor, routes, _, (field, value) = SOURCES[name]
    src, _ = make(name, routes)
    rows, _ = src.fetch(cursor)
    assert [r[field] for r in rows] == [value]


@pytest.mark.parametrize("bad", [(404, HTML), (500, "{}"), (200, HTML), (200, ""), (200, "{}")],
                         ids=["404", "500", "block page", "empty body", "empty object"])
@pytest.mark.parametrize("name", SOURCES)
def test_any_failed_request_stops_the_run(make, name, bad, tmp_path):
    cursor, routes, _, _ = SOURCES[name]
    src, net = make(name, routes)
    src.fetch(cursor)
    requests_made = 1 if name in MIRRORS else len(net.urls)
    for number in range(1, requests_made + 1):
        for cached in tmp_path.iterdir():
            cached.unlink()
        src, net = make(name, routes)
        net.bad, net.bad_at = bad, None if name in MIRRORS else number
        if (name, bad[0], number) == ("codifa_drugs", 404, 2):
            continue  # a detail page that is gone; tested below
        if (name, bad, number) == ("rxnorm_drugs", (200, "{}"), 11):
            continue  # an ingredient without an ATC code; tested below
        if (name, bad[0], number) == ("swissmedic_drugs", 200, 1):
            continue  # a page without the link: the known address is tried
        if name in RETRIED and bad[0] != 200:
            net.bad_at = None  # the engine asks again, so each attempt must fail
        with pytest.raises(STOPS):
            src.fetch(cursor)
            pytest.fail(f"request {number} was {bad} and the run went on: {net.urls}")


RETRIED = {"aemps_drugs", "openfda_labels"}


@pytest.mark.parametrize("name", SOURCES)
def test_changed_layout_stops_the_run(make, name):
    cursor, routes, (old, new), _ = SOURCES[name]
    src, _ = make(name, routes, lambda text: text.replace(old, new) if old != "CANCELLED" else "")
    with pytest.raises(STOPS):
        src.fetch(cursor)


@pytest.mark.parametrize("name, cursor, middle, last, after", [
    ("aemps_drugs", 2, {"totalFilas": 600, "resultados": []}, {"totalFilas": 200, "resultados": []}, None),
    ("chembl_drugs", 100, {"page_meta": {"total_count": 101}, "molecules": []},
     {"page_meta": {"total_count": 100}, "molecules": []}, None),
    ("dailymed_names", {"stage": "spls", "page": 2}, {"data": [], "metadata": {"total_pages": 2}},
     {"data": [], "metadata": {"total_pages": 1}}, None),
    ("who_inn", {"type_idx": 0, "skip": 100}, {"content": [], "total": 101}, {"content": [], "total": 100},
     {"type_idx": 1, "skip": 0}),
    ("openfda_labels", {"part": 5, "skip": 100}, {"meta": {"results": {"total": 101}}, "results": []},
     {"meta": {"results": {"total": 100}}, "results": []}, {"part": 6, "skip": 0}),
])
def test_empty_page_ends_a_listing_only_at_its_end(make, name, cursor, middle, last, after):
    src, _ = make(name, [("", js(last))])
    assert src.fetch(cursor) == ([], after)
    src, _ = make(name, [("", js(middle))])
    with pytest.raises(ValueError):
        src.fetch(cursor)


def test_failed_run_starts_again_at_the_same_letter(make, tmp_path):
    routes = [("grls", GRLS)]
    src, net = make("grls_drugs", routes)
    net.bad, net.bad_at = (500, ""), 4
    with pytest.raises(requests.HTTPError):
        src.run(tmp_path)
    src, net = make("grls_drugs", routes)
    src.run(tmp_path, limit=2)
    rows = [json.loads(line) for line in (tmp_path / "grls_drugs.jsonl").read_text().splitlines()]
    assert [r["query_letter"] for r in rows] == ["а", "б"]


def test_openfda_asks_with_spaces_and_passes_an_empty_month(make):
    src, net = make("openfda_labels", [])
    net.bad = (404, js({"error": {"code": "NOT_FOUND", "message": "No matches found!"}}))
    assert src.fetch({"part": 1, "skip": 0}) == ([], {"part": 2, "skip": 0})
    assert "effective_time%3A%5B20100101+TO+20100131%5D" in net.urls[0]
    assert len(net.urls) == 1


def test_openfda_partition_over_the_limit_of_the_api_raises(make):
    page = {"meta": {"results": {"total": 25_101}}, "results": [{"set_id": str(i)} for i in range(100)]}
    src, _ = make("openfda_labels", [("", js(page))])
    with pytest.raises(ValueError):
        src.fetch({"part": 5, "skip": 0})


def test_pubchem_compounds_without_synonyms_are_no_failure(make):
    routes = SOURCES["pubchem_compounds"][1]
    src, net = make("pubchem_compounds", routes)
    net.bad, net.bad_at = (404, js({"Fault": {"Code": "PUGREST.NotFound"}})), 4
    assert src.fetch(0)[0][0]["synonyms"] == []
    assert "/synonyms/" in net.urls[3]


def test_rxnorm_ingredient_without_atc_code(make):
    routes = [SOURCES["rxnorm_drugs"][1][0], ("property.json", "{}")]
    src, _ = make("rxnorm_drugs", routes)
    assert src.fetch(0)[0][0]["atc_codes"] == []


def test_codifa_drug_without_detail_page_keeps_its_name(make):
    src, net = make("codifa_drugs", SOURCES["codifa_drugs"][1])
    net.bad, net.bad_at = (404, HTML), 2
    assert [r["brand_name"] for r in src.fetch(0)[0]] == ["Aspirina"]


def test_atc_group_without_children(make):
    empty = '<a href="./?code=A01A">STOMATOLOGICAL PREPARATIONS</a><a href="./?code=A01">x</a>'
    src, _ = make("who_atc", [("code=A01A", empty), *SOURCES["who_atc"][1][2:]])
    assert src.fetch(0) == ([], None)


def test_chembl_flag_that_is_absent_is_unknown():
    row = all_sources()["chembl_drugs"]().map_row({"molecule_chembl_id": "CHEMBL2"})
    assert [row[f] for f in ("withdrawn_flag", "black_box_warning", "oral", "parenteral", "topical")] == [None] * 5


def test_pmda_checkpoint_past_the_list_ends(make):
    src, net = make("pmda_drugs", [])
    assert src.fetch(2) == ([], None)
    assert net.urls == []


def test_anmat_statistics_file_gives_no_rows(make):
    stats = js({"result": {"results": [{"resources": [{"format": "CSV", "url": "https://x/a.csv"},
                                                      {"format": "CSV", "url": "https://x/b.csv"}]}]}})
    src, _ = make("anmat_drugs", [("package_search", stats), SOURCES["anmat_drugs"][1][1],
                                  ("b.csv", '"provincia_id","consultas"\n"02",559785\n')])
    assert len(src.fetch(0)[0]) == 1
