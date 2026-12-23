"""Every source against a good answer and against answers that must stop the run.

Each body is short and has the layout of its source. The layouts of GRLS, DrugBank,
who_inn, KEGG and Codifa are invented; those of the other sources come from real
answers. Nothing reaches the network.
"""
import csv
import gzip
import http.server
import io
import json
import os
import shutil
import sys
import threading
import zipfile
from datetime import datetime
from pathlib import Path

import openpyxl
import pytest
import requests
import urllib3

import pysubstance.harvest  # noqa: F401  registers the sources
from harvestkit.engine import all_sources
from pysubstance.harvest import _checks

HTML = "<html><head><title>Just a moment...</title></head><body>Please wait</body></html>"
#: What a source may raise. A KeyError or AttributeError would be an accident.
STOPS = (ValueError, RuntimeError, requests.RequestException)


class Table:
    """A table of a source: its columns, its rows, and the columns that are read."""

    def __init__(self, columns, *rows, needed=None, header=True):
        self.columns = list(columns)
        self.rows = [list(r) for r in rows]
        self.needed = list(needed or columns)
        self.header = header

    def changed(self, kind, column, to=None):
        """A copy with one column removed, renamed, moved, or with another one before it."""
        at = self.columns.index(column)
        lines = [self.columns, *self.rows]
        if kind == "renamed":
            lines = [["New " + c if c == column else c for c in self.columns], *self.rows]
        elif kind == "removed":
            lines = [line[:at] + line[at + 1:] for line in lines]
        elif kind == "inserted":
            lines = [line[:at] + [extra] + line[at:] for line, extra in
                     zip(lines, ["Inserted"] + [f"Extra {n}" for n in range(len(self.rows))])]
        elif kind == "moved":
            lines = [(rest := line[:at] + line[at + 1:])[:to] + [line[at]] + rest[to:] for line in lines]
        return Table(lines[0], *lines[1:], needed=self.needed, header=self.header)

    def changes(self, kind):
        for column in self.needed:
            if kind != "moved":
                yield column, self.changed(kind, column)
            else:
                at = self.columns.index(column)
                for to in range(len(self.columns)):
                    if to != at:
                        yield column, self.changed(kind, column, to)

    # how a source sends the table
    def lines(self):
        return ([self.columns] if self.header else []) + self.rows

    def text(self, separator):
        out = io.StringIO()
        csv.writer(out, delimiter=separator, lineterminator="\n").writerows(self.lines())
        return out.getvalue()

    def plain(self, separator):
        return "".join(separator.join(line) + "\n" for line in self.lines())

    def html(self):
        return "<table>" + "".join(
            "<tr>" + "".join(f"<td>{c}</td>" for c in line) + "</tr>" for line in self.lines()) + "</table>"

    def records(self):
        return [dict(zip(self.columns, row)) for row in self.rows]

    def xlsx(self, *before, sheet="Sheet1"):
        wb = openpyxl.Workbook()
        wb.active.title = sheet
        for row in [*before, *self.lines()]:
            wb.active.append(row or [None])
        buf = io.BytesIO()
        wb.save(buf)
        return buf.getvalue()


def zipped(**files):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, text in files.items():
            zf.writestr(name + ".txt", text)
    return buf.getvalue()


def js(data):
    return json.dumps(data, ensure_ascii=False)


def nested(table, name, inner, how=lambda records: records[0]):
    """The records of ``table`` with those of ``inner`` in the field ``name``."""
    return [{**r, **({name: how(inner.records())} if name in r else {})} for r in table.records()]


def atc(*links, table=""):
    return "".join(f'<a href="./?code={c}">{n}</a>' for c, n in links) + table


ATC = [("A", "ALIMENTARY TRACT"), ("A01", "STOMATOLOGICALS"), ("A01A", "STOMATOLOGICAL PREPARATIONS"),
       ("A01AA", "Caries prophylactic agents"), ("A01AA01", "sodium fluoride")]
GRLS_FORM = '<form><input name="__VIEWSTATE" value="x"></form>'
PUBCHEM = js({"esearchresult": {"count": "1", "idlist": ["2244"]}})


def codifa(url, t):
    if url.count("/farmaci/") and url.rstrip("/").endswith("/x"):
        return "<dl>" + "".join(f"<dt>{c}</dt><dd>{v}</dd>" for c, v in zip(t[0].columns, t[0].rows[0])) + "</dl>"
    return f'<a href="{url.split("codifa.it")[1]}/x">Aspirina</a>'


def fass(url, t):
    cells = dict(zip(t[0].columns, t[0].rows[0]))
    tags = {"summary": "<summary>{}</summary>", "ol": "{}", "New summary": "<h4>{}</h4>",
            "New ol": '<p><a href="/product/1">{}</a></p>', "Inserted": "<p>{}</p>"}
    spans = '<ol><li><a href="/product/19770623000036">' + "".join(
        f"<span>{v}</span>" for v in t[1].rows[0]) + "</a></li></ol>"
    return "".join(tags[c].format(spans if c.endswith("ol") else v) for c, v in cells.items())


# name: (tables, [(part of the URL, body of the answer from the tables)], (field, its value in the first row))
SOURCES = {
    "aemps_drugs": ([
        Table(["nregistro", "nombre", "labtitular", "labcomercializador", "comerc", "receta", "generico",
               "huerfano", "viasAdministracion", "formaFarmaceutica", "vtm", "dosis"],
              ["42991", "A.A.S. 100 mg", "Stada", "Stadapharm", False, True, True, False, 0, 0, 0, "100 mg"]),
        Table(["id", "nombre"], [48, "VÍA ORAL"], needed=["nombre"]),
        Table(["id", "nombre"], [42, "COMPRIMIDO"], needed=["nombre"]),
        Table(["id", "nombre"], [387, "ácido acetilsalicílico"], needed=["nombre"])],
        [("cima", lambda t: js({"totalFilas": 1, "tamanioPagina": 200, "resultados": [
            {**r, **{k: v for k, v in (("viasAdministracion", t[1].records()),
                                       ("formaFarmaceutica", t[2].records()[0]),
                                       ("vtm", t[3].records()[0])) if k in r}} for r in t[0].records()]}))],
        ("comercializado", False)),
    "anmat_drugs": ([Table(
        ["LABORATORIO TITULAR", "N° CERTIFICADO", "NOMBRE COMERCIAL", "NOMBRE GENERICO", "CONCENTRACIÓN",
         "FORMA FARMACÉUTICA", "PRESENTACIÓN"],
        ["KLONAL S.R.L.", "41042", "IBUPROFENO KLONAL", "IBUPROFENO", "2%", "SUSPENSIÓN", "96 FRASCOS"])],
        [("package_search", lambda t: js({"result": {"results": [{"resources": [
            {"format": "CSV", "url": "https://x/a.csv"}]}]}})), ("a.csv", lambda t: t[0].text(","))],
        ("numero_certificado", "41042")),
    "ansm_drugs": ([
        Table(range(8),
              ["61266250", "pommade", "42215", "RÉTINOL", "1 g", "100 g de pommade", "SA", "1"],
              ["60002283", "comprimé pelliculé", "42216", "ANASTROZOLE", "1,00 mg", "un comprimé", "FT", "2"],
              needed=[0, 2, 3, 4, 6, 7], header=False),
        Table(range(12),
              ["61266250", "A 313 200 000 UI, pommade", "pommade", "cutanée", "Autorisation active",
               "Procédure nationale", "Commercialisée", "12/03/1998", "", "", "PHARMA DEVELOPPEMENT", "Non"],
              ["60002283", "ANASTROZOLE ACCORD 1 mg, comprimé pelliculé", "comprimé pelliculé", "orale",
               "Autorisation retirée", "Procédure décentralisée", "Non commercialisée", "02/02/2010", "Alerte",
               "EU/1/01/185", "ACCORD HEALTHCARE", "Oui"],
              needed=[0, 1, 2, 3, 4, 6, 10], header=False)],
        [("COMPO", lambda t: t[0].text("\t")), ("CIS_bdpm", lambda t: t[1].text("\t"))],
        ("status", "Autorisation active")),
    "anvisa_drugs": ([Table(
        ["TIPO_PRODUTO", "NOME_PRODUTO", "DATA_FINALIZACAO_PROCESSO", "CATEGORIA_REGULATORIA",
         "NUMERO_REGISTRO_PRODUTO", "DATA_VENCIMENTO_REGISTRO", "NUMERO_PROCESSO", "CLASSE_TERAPEUTICA",
         "EMPRESA_DETENTORA_REGISTRO", "SITUACAO_REGISTRO", "PRINCIPIO_ATIVO"],
        ["MEDICAMENTO", "DOPAMINA", "10/01/2011", "Genérico", "172870153", "032013", "25351202416201096",
         "VASOCONSTRITORES", "HYPERA S.A.", "Inativo", "cloridrato de dopamina"])],
        [("anvisa", lambda t: t[0].text(";"))], ("situacao", "Inativo")),
    "cbg_drugs": ([Table(
        ["REGISTRATIENUMMER", "SOORT", "PRODUCTNAAM", "INSCHRIJVINGSDATUM", "HANDELSVERGUNNINGHOUDER",
         "AFLEVERSTATUS", "FARMACEUTISCHEVORM", "ATC", "WERKZAMESTOFFEN"],
        ["126327", "RVG", "Digoxine", "2020/04/20", "Eureco-Pharma", "Uitsluitend recept", "Oplossing",
         "C01AA05", "DIGOXINE"],
        needed=["REGISTRATIENUMMER", "PRODUCTNAAM", "INSCHRIJVINGSDATUM", "HANDELSVERGUNNINGHOUDER",
                "AFLEVERSTATUS", "FARMACEUTISCHEVORM", "ATC", "WERKZAMESTOFFEN"])],
        [("metadata.csv", lambda t: t[0].text("|"))], ("afleverstatus", "Uitsluitend recept")),
    "chembl_drugs": ([
        Table(["molecule_chembl_id", "pref_name", "max_phase", "molecule_type", "first_approval",
               "atc_classifications", "usan_stem", "usan_stem_definition", "oral", "parenteral", "topical",
               "withdrawn_flag", "black_box_warning", "molecule_structures", "molecule_synonyms",
               "cross_references"],
              ["CHEMBL2", "PRAZOSIN", "4.0", "Small molecule", 1976, ["C02CA01"], "-azosin", "antihypertensives",
               True, False, False, True, 1, 0, 0, 0]),
        Table(["standard_inchi", "canonical_smiles"], ["InChI=1S/C19", "COc1cc2"]),
        Table(["synonyms", "syn_type"], ["Prazosin", "INN"]),
        Table(["xref_src", "xref_id"], ["PubChem", "4893"])],
        [("chembl", lambda t: js({"page_meta": {"total_count": 1}, "molecules": [
            {**r, **{k: v for k, v in (("molecule_structures", t[1].records()[0]),
                                       ("molecule_synonyms", t[2].records()),
                                       ("cross_references", t[3].records())) if k in r}}
            for r in t[0].records()]}))], ("withdrawn_flag", True)),
    "codifa_drugs": ([Table(["Principio attivo", "Classe terapeutica", "ATC", "Forma farmaceutica"],
                            ["Acido acetilsalicilico", "Analgesici", "N02BA01", "Compresse"])],
                     [("/farmaci/", codifa)], ("atc", "N02BA01")),
    "dailymed_names": ([Table(["name_type", "drug_name"], ["B", "Tylenol"]),
                        Table(["title", "setid", "published_date", "spl_version"],
                              ["TYLENOL TABLET", "s1", "Jan 1, 2020", 3],
                              needed=["title", "setid", "published_date"])],
                       [("drugnames", lambda t: js({"data": t[0].records(), "metadata": {"total_pages": 1}})),
                        ("spls", lambda t: js({"data": t[1].records(), "metadata": {"total_pages": 1}}))],
                       ("drug_name", "Tylenol")),
    "drugbank_open": ([Table(
        ["DrugBank ID", "Name", "CAS Number", "UNII", "Synonyms", "Standard InChI", "Standard InChI Key", "SMILES",
         "Formula", "Groups", "ATC Codes", "Description", "Indication", "Pharmacodynamics", "Mechanism of Action",
         "Food Interactions", "Categories"],
        ["DB00001", "Rofecoxib", "162011-90-7", "0QTW8Z7MCR", "Vioxx|MK 966", "InChI=1S/C17", "RZJQGNCSTQAWON",
         "CS(=O)", "C17H14O4S", "approved; withdrawn", "M01AH02", "A drug", "Pain", "Inhibits", "COX-2",
         "Take with food", "Analgesics"])],
        [("drugbank", lambda t: t[0].text(","))], ("groups", ["approved", "withdrawn"])),
    "ema_epar": ([Table(
        ["Category", "Name of medicine", "EMA product number", "Medicine status",
         "International non-proprietary name (INN) / common name", "Active substance", "Therapeutic area (MeSH)",
         "ATC code (human)", "ATCvet code (veterinary)", "Therapeutic indication", "Biosimilar", "Generic",
         "Orphan medicine", "Marketing authorisation date", "Refusal of marketing authorisation date",
         "Medicine URL"],
        ["Human", "Zyntabac", "EMEA/H/C/1", "Withdrawn", "bupropion", "bupropion hydrochloride", "Smoking",
         "N06AX12", None, "To stop smoking", "No", "Yes", "No.", "01/02/2010", None, "https://ema/zyntabac"],
        ["Veterinary", "Equilis", "EMEA/V/C/2", "Authorised", "vaccine", "horse vaccine", "Horses", None,
         "QI05AL01", "Horses", "no", "yes", "no.", "01/02/2012", None, "https://ema/equilis"],
        needed=["Name of medicine", "EMA product number", "Medicine status",
                "International non-proprietary name (INN) / common name", "Active substance",
                "Therapeutic area (MeSH)", "ATC code (human)", "ATCvet code (veterinary)", "Biosimilar", "Generic",
                "Orphan medicine", "Marketing authorisation date", "Medicine URL"])],
        [("ema.europa", lambda t: t[0].xlsx(["Content type:", "Medicine"], []))],
        ("authorisation_status", "Withdrawn")),
    "fass_drugs": ([Table(["summary", "ol"], ["Alvedon", "-"]),
                    Table(["dosage form", "company"], ["Tablett, 500 mg", "Haleon"])],
                   [("fass", fass)], ("dosage_form", "Tablett, 500 mg")),
    "fda_ndc": ([Table(
        ["PRODUCTID", "PRODUCTNDC", "PRODUCTTYPENAME", "PROPRIETARYNAME", "PROPRIETARYNAMESUFFIX",
         "NONPROPRIETARYNAME", "DOSAGEFORMNAME", "ROUTENAME", "STARTMARKETINGDATE", "ENDMARKETINGDATE",
         "MARKETINGCATEGORYNAME", "APPLICATIONNUMBER", "LABELERNAME", "SUBSTANCENAME",
         "ACTIVE_NUMERATOR_STRENGTH", "ACTIVE_INGRED_UNIT", "PHARM_CLASSES", "DEASCHEDULE",
         "LISTING_RECORD_CERTIFIED_THROUGH"],
        ["id1", "0002-0152", "HUMAN PRESCRIPTION DRUG", "OxyContin", "ER", "oxycodone", "TABLET", "ORAL", "20240328",
         "20270101", "NDA", "NDA022272", "Purdue", "OXYCODONE HYDROCHLORIDE", "10", "mg/1", "Opioid Agonist",
         "CII", "20271231"])],
        [("ndctext", lambda t: zipped(product=t[0].plain("\t")))], ("deaschedule", "CII")),
    "fda_orange_book": ([Table(
        ["Ingredient", "DF;Route", "Trade_Name", "Applicant", "Strength", "Appl_Type", "Appl_No", "Product_No",
         "TE_Code", "Approval_Date", "RLD", "RS", "Type", "Applicant_Full_Name"],
        ["BUDESONIDE", "AEROSOL, FOAM;RECTAL", "UCERIS", "SALIX", "2MG", "N", "205613", "001", "AB", "Oct 7, 2014",
         "Yes", "No", "DISCN", "SALIX INC"])],
        [("76860", lambda t: zipped(products=t[0].plain("~")))], ("drug_type", "DISCN")),
    "grls_drugs": ([Table(
        ["Регистрационный номер", "Дата регистрации", "Торговое наименование", "МНН или группировочное наименование",
         "Производитель", "Страна", "Форма выпуска", "Дозировка"],
        ["П N011", "01.02.2010", "Аспирин", "ацетилсалициловая кислота", "Байер", "Германия", "таблетки", "500 мг"],
        needed=["Регистрационный номер", "Торговое наименование", "МНН или группировочное наименование",
                "Производитель", "Страна", "Форма выпуска", "Дозировка"])],
        [("grls", lambda t: GRLS_FORM + t[0].html())], ("inn_mnn", "ацетилсалициловая кислота")),
    "health_canada_drugs": ([
        Table(range(14),
              ["10000", "", "Veterinary", "00813761", "LINCOMIX", "", "N", "69580", "1", "30-JAN-2024",
               "0105826008", "Vétérinaire", "", ""],
              ["92506", "CAT IV - SUNBURN PROTECTANTS", "Human", "02510804", "COOLA", "SPF 50", "Y", "", "1",
               "18-JAN-2024", "0451521100", "Humain", "COOLA FR", "FPS 50"], needed=[0, 2, 3, 4, 5, 8, 9],
              header=False),
        Table(range(15),
              ["10000", "424", "LINCOMYCIN", "I", "250", "MG", "", "", "N", "", "FREEFORM TEXT", "Lincomycine", "MG", "", ""],
              ["92506", "23935", "AVOBENZONE", "I", "2.5", "%", "", "100", "Y", "VIAL", "",
               "Avobenzone (fr)", "%", "", "Fiole"], needed=[0, 2, 4, 5, 9, 11], header=False),
        Table(range(18),
              *[[code, "ATL07", "3659", name, "DIN_OWNER", "Y", "Y", "Y", "N", "", "9600 BOUL.", "MONTREAL",
                 "QUEBEC", "CANADA", "H1J 3B6", "", "QUÉBEC", "CANADA"]
                for code, name in (("10000", "PFIZER INC"), ("92506", "COOLA LLC"))], needed=[0, 3, 4], header=False),
        Table(range(7),
              ["10000", "Y", "CANCELLED POST MARKET", "02-JAN-2020", "ANNULÉ", "1234", "31-DEC-2019"],
              ["10000", "N", "MARKETED", "01-JAN-1990", "COMMERCIALISÉ", "", ""],
              ["92506", "Y", "MARKETED", "01-JAN-2001", "COMMERCIALISÉ", "", ""], needed=[0, 1, 2], header=False),
        Table(range(4), ["10000", "134", "SOLUTION", "Solution"], ["92506", "42", "LOTION", "Lotion"],
              ["92506", "14", "CREAM", "Crème"], needed=[0, 2], header=False)],
        [("canada.ca", lambda t: zipped(drug=t[0].text(","), ingred=t[1].text(","), comp=t[2].text(","),
                                        status=t[3].text(","), form=t[4].text(",")))],
        ("status", "CANCELLED POST MARKET")),
    "isp_drugs": ([Table(["N° Registro", "Nombre Producto", "Razon Social Titular", "Condicion Venta"],
                         ["B-1", "FLUAD", "NOVARTIS", "Directa"])],
                  [("datos.gob.cl", lambda t: t[0].text(";"))], ("nombre_producto", "FLUAD")),
    "kegg_drugs": ([Table(["ENTRY", "NAME", "FORMULA", "CLASS"],
                          ["D00001                      Drug", "Water (JP19/USP)", "H2O", "Solvent"])],
                   [("info/drug", "drug             Drugs\ndr               1 entries\n"),
                    ("list/drug", lambda t: "D00001\tWater (JP19/USP)\n"),
                    ("get/", lambda t: "".join(f"{c:<12}{v}\n" for c, v in zip(t[0].columns, t[0].rows[0])) + "///\n")],
                   ("formula", "H2O")),
    "openfda_labels": ([
        Table(["set_id", "id", "effective_time", "openfda", "indications_and_usage", "warnings", "boxed_warning",
               "dosage_and_administration", "drug_interactions", "adverse_reactions", "description",
               "active_ingredient", "inactive_ingredient", "spl_product_data_elements"],
              ["s1", "i1", "20200101", 0, *[[f"text {n}"] for n in range(10)]]),
        Table(["brand_name", "generic_name", "manufacturer_name", "product_type", "route", "substance_name", "unii",
               "application_number", "rxcui", "package_ndc", "spl_id"],
              *[[[f"value {n}"] for n in range(11)]])],
        [("label.json", lambda t: js({"meta": {"results": {"total": 1}}, "results": nested(t[0], "openfda", t[1])}))],
        ("boxed_warning", "text 2")),
    "pharmac_drugs": ([Table(
        ["Chemical", "Presentation", "Brand", "Pharmacode", "NZMT CTPP ID", "Price", "Subsidy", "Alternate", "Per",
         "Fully subsidised"],
        ["Abacavir", "Tab 300 mg", "Ziagen", "378038", "50079", "181", "180", "182", "60 tab", "Yes"],
        needed=["Chemical", "Presentation", "Brand", "Pharmacode", "NZMT CTPP ID", "Subsidy", "Fully subsidised"])],
        [("pharmac", lambda t: t[0].xlsx([], [], sheet="Community Medicines"))], ("subsidy", "180")),
    "pmda_drugs": ([Table(["Brand Name", "Non-proprietary Name", "Approved In", "Review Report (EN)"],
                          ["Abilify", "aripiprazole", "January 2006", "PDF"],
                          needed=["Brand Name", "Non-proprietary Name", "Approved In"])],
                   [("pmda", lambda t: "<table><tr><th>A</th></tr></table>" + t[0].html())], ("brand_name", "Abilify")),
    "pubchem_compounds": ([
        Table(["CID", "IUPACName", "MolecularFormula", "MolecularWeight", "ConnectivitySMILES", "InChI", "InChIKey",
               "Charge", "XLogP", "ExactMass"],
              [2244, "2-acetyloxybenzoic acid", "C9H8O4", "180.16", "CC(=O)O", "InChI=1S/C9", "BSYNRYMUTXBXSQ", 0, 1.2,
               "180.04"]),
        Table(["CID", "Synonym"], [2244, ["aspirin"]])],
        [("esearch", lambda t: PUBCHEM),
         ("/property/", lambda t: js({"PropertyTable": {"Properties": t[0].records()}})),
         ("/synonyms/", lambda t: js({"InformationList": {"Information": t[1].records()}}))],
        ("canonical_smiles", "CC(=O)O")),
    "rxnorm_drugs": ([Table(["rxcui", "name", "tty"], ["1191", "aspirin", "IN"]),
                      Table(["propName", "propValue"], ["ATC", "N02BA01"], needed=["propValue"])],
                     [("allconcepts", lambda t: js({"minConceptGroup": {"minConcept": t[0].records()}})),
                      ("property.json", lambda t: js({"propConceptGroup": {"propConcept": t[1].records()}}))],
                     ("atc_codes", ["N02BA01"])),
    "swissmedic_drugs": ([Table(
        ["Zulassungs-\nnummer\n\nN° d'autorisation", "Dosisstärke-nummer \n\nN° de dosage",
         "Bezeichnung des Arzneimittels\n\n\nDénomination du médicament",
         "Zulassungsinhaberin\n\n\nTitulaire de l'autorisation", "Heilmittelcode\n\n\nCatégorie du médicament ",
         "ATC-Code\n\n\nCode ATC", "Erstzulassungs-datum Arzneimittel\nDate de première autorisation du médicament",
         "Zul.datum Dosisstärke \n\nDate d'autorisation du dosage",
         "Abgabekategorie Dosisstärke \n\nCat. de remise du dosage",
         "Abgabekategorie Arzneimittel\n\nCat. de remise du médicament",
         "Wirkstoff(e)\n\n\nPrincipe(s) actif(s)"],
        [417, 1, "Aspirin", "Bayer", "Synthetika", "N02BA01", datetime(1975, 10, 24), datetime(1980, 1, 1), "B", "D",
         "acidum acetylsalicylicum"])],
        [("verzeichnisse", lambda t: '<a href="/dam/jcr:6/Erweiterte_Arzneimittelliste%20HAM_ind_1.2.xlsx">x</a>'),
         (".xlsx", lambda t: t[0].xlsx(*[[]] * 6))], ("atc_code", "N02BA01")),
    "titck_drugs": ([Table(["İlaç Adı", "Barkod", "ATC Kodu", "ATC Adı", "Firma Adı", "Reçete Türü", "Durumu"],
                           ["PAROL", "869", "N02BE01", "paracetamol", "ATABAY", "Normal", "Aktif"])],
                    [("dinamikmodul", lambda t: '<a href="https://x/list.xlsx">x</a>'),
                     ("list.xlsx", lambda t: t[0].xlsx([], []))], ("ilac_adi", "PAROL")),
    "who_atc": ([Table(["ATC code", "Name", "DDD", "U", "Adm.R", "Note"],
                       ["A01AA01", "sodium fluoride", "1.1", "mg", "O", "0.5 mg fluoride"])],
                [("code=A01AA", lambda t: atc(*ATC, table=t[0].html())), ("code=A01A", lambda t: atc(*ATC[:4])),
                 ("code=A01", lambda t: atc(*ATC[:3])), ("atc_ddd_index", lambda t: atc(*ATC[:2]))],
                ("ddd", "1.1")),
    "who_inn": ([Table(["_approvalIDDisplay", "_name", "names", "codes", "substanceClass", "status"],
                       ["R16", "ASPIRIN", 0, 0, "chemical", "approved"]),
                 Table(["name", "type"], ["Aspirin", "INN"]),
                 Table(["code", "codeSystem"], ["50-78-2", "CAS"])],
                [("ncats", lambda t: js({"total": 1, "content": [
                    {**r, **{k: v for k, v in (("names", t[1].records()), ("codes", t[2].records())) if k in r}}
                    for r in t[0].records()]}))], ("unii", "R16")),
}
SOURCES["fda_ndc"][0][0].needed.remove("PRODUCTID")  # it is not read
#: The Swissmedic columns "Dosisstärke" are not read.
SOURCES["swissmedic_drugs"][0][0].needed = [
    c for c in SOURCES["swissmedic_drugs"][0][0].columns if "Dosisstärke" not in c]

#: These try another mirror when one fails, so only a failure of all stops them.
MIRRORS = {"health_canada_drugs"}


class Net:
    """Answers from ``routes``; request number ``bad_at`` (or all) gets ``bad``."""

    def __init__(self, routes, tables):
        self.routes, self.tables = routes, tables
        self.urls, self.bad, self.bad_at, self.headers = [], None, None, {}

    def body(self, url):
        for part, body in self.routes:
            if part in url:
                if not callable(body):
                    return body
                return body(url, self.tables) if body in (codifa, fass) else body(self.tables)
        raise AssertionError(f"no route for {url}")

    def answer(self, url, params):
        full = requests.Request("GET", url, params=params).prepare().url
        self.urls.append(full)
        if self.bad and self.bad_at in (None, len(self.urls)):
            status, body = self.bad
        else:
            status, body = 200, self.body(full)
        resp = requests.Response()
        resp.status_code, resp.url = status, full
        # urllib3 before 2 does not enforce the length.
        resp.raw = urllib3.HTTPResponse(io.BytesIO(body.encode() if isinstance(body, str) else body), self.headers,
                                        preload_content=False, enforce_content_length=False)
        resp.encoding = "utf-8"
        return resp


@pytest.fixture
def make(monkeypatch, tmp_path):
    def build(name, routes=None, tables=None, folder=tmp_path):
        net = Net(SOURCES[name][1] if routes is None else routes, tables or SOURCES[name][0])

        class Session(requests.Session):
            def request(self, method, url, params=None, **kwargs):
                return net.answer(url, params)

        monkeypatch.setitem(sys.modules, "unblock_requests", None)
        monkeypatch.setattr(requests, "Session", Session)
        src = all_sources()[name](delay=0)
        src.backoff_base = 0
        src._output_dir = folder
        return src, net
    return build


def test_the_table_has_every_source():
    assert set(SOURCES) == {n for n, c in all_sources().items() if c.__module__.startswith("pysubstance.")}


RETRIED = {"aemps_drugs", "openfda_labels"}
#: The requests of this source that have an honest answer of this kind.
HONEST = {
    ("codifa_drugs", 404, 2),  # a detail page that is gone
    ("rxnorm_drugs", "{}", 11),  # an ingredient without an ATC code
}


def cursor_of(name):
    return {"openfda_labels": {"part": 5, "skip": 0}}.get(name) or all_sources()[name]().initial_cursor()


@pytest.mark.parametrize("name", SOURCES)
def test_good_answer(make, name):
    field, value = SOURCES[name][2]
    src, _ = make(name)
    rows, _ = src.fetch(cursor_of(name))
    assert rows[0][field] == value


@pytest.mark.parametrize("bad", [(404, HTML), (500, "{}"), (200, HTML), (200, ""), (200, "{}")],
                         ids=["404", "500", "block page", "empty body", "empty object"])
@pytest.mark.parametrize("name", SOURCES)
def test_any_failed_request_stops_the_run(make, name, bad, tmp_path):
    src, net = make(name)
    src.fetch(cursor_of(name))
    for number in range(1, (1 if name in MIRRORS else len(net.urls)) + 1):
        if HONEST & {(name, bad[0], number), (name, bad[1], number)}:
            continue
        folder = tmp_path / str(number)
        folder.mkdir()
        src, net = make(name, folder=folder)
        # The engine asks again, and the mirrors are other addresses: each request must fail.
        everywhere = name in MIRRORS or (name in RETRIED and bad[0] != 200)
        net.bad, net.bad_at = bad, None if everywhere else number
        with pytest.raises(STOPS):
            src.fetch(cursor_of(name))
            pytest.fail(f"request {number} was {bad} and the run went on: {net.urls}")


@pytest.fixture
def harvest(make, tmp_path, monkeypatch):
    """The rows of a whole harvest from the given tables."""
    parts = all_sources()["openfda_labels"]().partitions()[-2:]
    monkeypatch.setattr(all_sources()["openfda_labels"], "partitions", lambda self: parts)
    for path, values in {"grls_drugs._QUERIES": ["а"], "codifa_drugs._LETTERS": ["a"], "fass_drugs.LETTERS": ["a"],
                         "who_inn.NAME_TYPES": ["INN"], "rxnorm.TARGET_TTYS": ["IN"]}.items():
        monkeypatch.setattr(f"pysubstance.harvest.{path}", values)
    runs = iter(range(10 ** 6))

    def run(name, tables):
        folder = tmp_path / str(next(runs))
        src, _ = make(name, tables=tables, folder=folder)
        src.run(folder)
        return [json.loads(line) for line in (folder / f"{name}.jsonl").read_text().splitlines()]
    return run


@pytest.mark.parametrize("kind", ["removed", "renamed", "inserted", "moved"])
@pytest.mark.parametrize("name", SOURCES)
def test_changed_column_gives_the_right_value_or_an_error(harvest, name, kind):
    tables = SOURCES[name][0]
    right = harvest(name, tables)
    assert right
    wrong = []
    for at, table in enumerate(tables):
        if kind == "renamed" and not table.header:
            continue
        for column, changed in table.changes(kind):
            try:
                rows = harvest(name, tables[:at] + [changed] + tables[at + 1:])
            except STOPS:
                continue
            if rows != right or kind == "removed":
                wrong.append((at, column, changed.columns, rows[0]))
    assert not wrong, wrong[:3]


@pytest.mark.parametrize("name", SOURCES)
def test_the_good_answer_fills_every_field(harvest, name):
    rows = harvest(name, SOURCES[name][0])
    empty = {f for f in rows[0] if all(r.get(f) in (None, "", []) for r in rows)}
    assert not empty


CACHED = {"fda_ndc": "_fda_ndc.zip", "swissmedic_drugs": "_swissmedic_extended.xlsx",
          "pharmac_drugs": "_pharmac_drugs.xlsx", "health_canada_drugs": "_health_canada_allfiles.zip"}


@pytest.mark.parametrize("name", CACHED)
def test_damaged_cache_file_is_fetched_again(make, name, tmp_path):
    good = make(name)[0].fetch(0)
    whole = (tmp_path / CACHED[name]).read_bytes()
    for damaged in (whole[:len(whole) // 2], b"", whole[:60] + b"\0" * 20 + whole[80:]):
        (tmp_path / CACHED[name]).write_bytes(damaged)
        src, net = make(name)
        net.bad = (500, "")
        with pytest.raises(STOPS):
            src.fetch(0)
        assert make(name)[0].fetch(0) == good
        assert [p.name for p in tmp_path.iterdir()] == [CACHED[name]]


def with_new_value(name):
    """The tables of a source of CACHED in a later month: the checked field has another value."""
    field, value = SOURCES[name][2]
    new = {"fda_ndc": "CIII", "health_canada_drugs": "MARKETED", "pharmac_drugs": "181",
           "swissmedic_drugs": "1999-01-01"}[name]
    return field, new, [Table(t.columns, *[[new if str(c) in (value, value + " 00:00:00") else c for c in row] for row in t.rows],
                              needed=t.needed, header=t.header) for t in SOURCES[name][0]]


@pytest.mark.parametrize("name", CACHED)
def test_a_new_harvest_reads_the_new_file_of_the_site(make, name):
    make(name)[0].fetch(0)
    field, new, tables = with_new_value(name)
    assert make(name, tables=tables)[0].fetch(0)[0][0][field] == new


@pytest.mark.parametrize("bad", [(500, ""), (200, HTML)], ids=["500", "block page"])
@pytest.mark.parametrize("name", CACHED)
def test_the_earlier_file_stands_in_when_the_site_gives_none(make, name, bad, tmp_path, caplog):
    good = make(name)[0].fetch(0)
    os.utime(tmp_path / CACHED[name], (0, 1_700_000_000))
    src, net = make(name)
    net.bad = bad
    assert src.fetch(0) == good
    assert "2023-11-1" in caplog.text and CACHED[name] in caplog.text
    assert [p.name for p in tmp_path.iterdir()] == [CACHED[name]]


def unreadable(name):
    """A whole file of a source of CACHED without the table that is read."""
    if name in ("fda_ndc", "health_canada_drugs"):
        return zipped(readme="moved")
    return Table(["Notice"], ["moved"]).xlsx(sheet="Other")


@pytest.mark.parametrize("name", CACHED)
def test_a_whole_file_that_cannot_be_read_does_not_replace_the_earlier_one(make, name, tmp_path, caplog):
    good = make(name)[0].fetch(0)
    whole = (tmp_path / CACHED[name]).read_bytes()
    os.utime(tmp_path / CACHED[name], (0, 1_700_000_000))
    routes = [(part, (lambda t: unreadable(name)) if part != "verzeichnisse" else body)
              for part, body in SOURCES[name][1]]
    for _ in range(2):
        assert make(name, routes)[0].fetch(0) == good
        assert "2023-11-1" in caplog.text
        assert (tmp_path / CACHED[name]).read_bytes() == whole
        assert [p.name for p in tmp_path.iterdir()] == [CACHED[name]]
    (tmp_path / CACHED[name]).unlink()
    with pytest.raises(STOPS):
        make(name, routes)[0].fetch(0)
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("name", CACHED)
def test_the_replaced_file_is_kept_as_old(make, name, tmp_path):
    """A user can have placed it by hand."""
    good = make(name)[0].fetch(0)
    first = (tmp_path / CACHED[name]).read_bytes()
    routes = [(part, (lambda t: first) if part != "verzeichnisse" else body) for part, body in SOURCES[name][1]]
    tables = with_new_value(name)[2]
    make(name, tables=tables)[0].fetch(0)
    second = (tmp_path / CACHED[name]).read_bytes()
    old = tmp_path / (CACHED[name] + ".old")
    assert second != first == old.read_bytes()
    same = [(part, (lambda t: second) if part != "verzeichnisse" else body) for part, body in SOURCES[name][1]]
    make(name, same)[0].fetch(0)
    assert old.read_bytes() == first, "the same file again is no new one"
    (tmp_path / CACHED[name]).write_bytes(second[:50])
    src, net = make(name)
    net.bad = (500, "")
    assert src.fetch(0) == good
    assert make(name, routes)[0].fetch(0) == good
    assert old.read_bytes() == first, "a damaged file replaces nothing"


@pytest.mark.parametrize("name", CACHED)
def test_a_saved_file_is_read_without_a_request_when_the_user_asks(make, name, tmp_path, monkeypatch, caplog):
    good = make(name)[0].fetch(0)
    os.utime(tmp_path / CACHED[name], (0, 1_700_000_000))
    monkeypatch.setenv("PYSUBSTANCE_USE_SAVED", "1")
    src, net = make(name, tables=with_new_value(name)[2])
    assert src.fetch(0) == good
    assert net.urls == []
    assert "2023-11-1" in caplog.text
    (tmp_path / CACHED[name]).write_bytes(b"PK cut")
    assert make(name)[0].fetch(0) == good


@pytest.mark.parametrize("name", CACHED)
def test_a_refresh_uses_the_file_of_the_dataset_folder(make, name, tmp_path):
    """harvestkit --refresh collects in the folder "<dataset>.refresh"."""
    good = make(name)[0].fetch(0)
    refresh = tmp_path / f"{name}.refresh"
    src, net = make(name, folder=refresh)
    net.bad = (500, "")
    assert src.fetch(0) == good
    assert not list(refresh.iterdir())


def health_canada(date, status):
    """The tables of an extract whose newest change has this date."""
    tables = [Table(t.columns, *t.rows, needed=t.needed, header=t.header) for t in SOURCES["health_canada_drugs"][0]]
    tables[0].rows = [[date if c == "30-JAN-2024" else c for c in row] for row in tables[0].rows]
    tables[3].rows = [[status if c == "CANCELLED POST MARKET" else c for c in row] for row in tables[3].rows]
    return tables


@pytest.mark.parametrize("date, taken", [("29-JAN-2024", False), ("30-JAN-2024", True), ("01-FEB-2024", True),
                                         ("30-FEB-2024", False)])
@pytest.mark.parametrize("address", ["dpd_data_extract.zip", "health-products.canada.ca"])
def test_a_fallback_address_does_not_replace_a_newer_file(make, address, date, taken, tmp_path, caplog):
    make("health_canada_drugs")[0].fetch(0)
    whole = SOURCES["health_canada_drugs"][1][0][1]
    tables = health_canada(date, "DORMANT")
    src, _ = make("health_canada_drugs", [(address, whole), ("", HTML)], tables=tables)
    assert src.fetch(0)[0][0]["status"] == ("DORMANT" if taken else "CANCELLED POST MARKET")
    assert (tmp_path / (CACHED["health_canada_drugs"] + ".old")).exists() == taken
    assert ("saved on" in caplog.text) != taken


def test_the_first_address_of_health_canada_replaces_the_file_at_any_date(make):
    make("health_canada_drugs")[0].fetch(0)
    src, _ = make("health_canada_drugs", tables=health_canada("29-JAN-2024", "DORMANT"))
    assert src.fetch(0)[0][0]["status"] == "DORMANT"


def test_an_archived_copy_does_not_replace_the_earlier_file(make):
    """The user can place the file of Health Canada by hand; the copy of the archive can be older."""
    field, new, tables = with_new_value("health_canada_drugs")
    zipped_tables = SOURCES["health_canada_drugs"][1][0][1]
    routes = [("web.archive.org/cdx", js([["timestamp", "original"], ["20230101000000", "https://x/allfiles.zip"]])),
              ("web.archive.org/web", zipped_tables), ("canada.ca", HTML)]
    first = make("health_canada_drugs", routes)[0].fetch(0)[0]
    assert first[0][field] == SOURCES["health_canada_drugs"][2][1]
    make("health_canada_drugs", tables=tables)[0].fetch(0)
    assert make("health_canada_drugs", routes)[0].fetch(0)[0][0][field] == new


LISTS = ["anvisa_drugs", "cbg_drugs", "isp_drugs"]


@pytest.mark.parametrize("name", LISTS)
def test_a_list_that_is_cut_at_a_line_end_stops(make, name):
    src, net = make(name)
    whole = net.body(SOURCES[name][1][0][0]).encode()
    net.headers = {"Content-Length": str(len(whole))}
    assert src.fetch(0)[0]
    net.headers = {"Content-Length": str(len(whole + whole.splitlines(keepends=True)[-1]))}
    with pytest.raises(ValueError, match="Content-Length"):
        src.fetch(0)


@pytest.mark.parametrize("headers, sent", [
    ({"Content-Encoding": "gzip", "Content-Length": "{}"}, gzip.compress(b"line\n" * 1000)),
    ({"Content-Length": "{0}, {0}"}, b"line\n" * 1000),
    ({"Content-Length": "{}", "Transfer-Encoding": "chunked"}, b"1388\r\n" + b"line\n" * 1000 + b"\r\n0\r\n\r\n"),
], ids=["compressed", "doubled", "chunked"])
def test_whole_answers_over_the_loopback_address(headers, sent):
    """The length is that of the compressed bytes. Some servers send it twice, or with chunks."""
    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            for name, value in headers.items():
                self.send_header(name, value.format(len(sent)))
            self.end_headers()
            self.wfile.write(sent)

        def log_message(self, *args):
            pass

    server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.handle_request, daemon=True).start()
    answer = requests.get(f"http://127.0.0.1:{server.server_port}/", timeout=10)
    server.server_close()
    assert len(answer.content) == 5000
    _checks.need_whole("x", answer)


@pytest.mark.parametrize("count, whole", [("1", True), ("2", False), ("12,935", False)])
def test_kegg_list_must_have_as_many_drugs_as_kegg_says(make, count, whole):
    info = f"drug             Drugs\ndr               {count} entries\n                 Last update 2026/12/22\n"
    src, _ = make("kegg_drugs", [("info/drug", info), *SOURCES["kegg_drugs"][1][1:]])
    if whole:
        assert src.fetch(0)[0]
    else:
        with pytest.raises(ValueError, match="1 of"):
            src.fetch(0)


@pytest.mark.parametrize("second, whole", [("1", True), ("2", False)])
def test_kegg_is_asked_again_when_the_list_is_short(make, second, whole):
    """KEGG can remove an entry between the two requests."""
    counts = iter(["2", second])
    src, _ = make("kegg_drugs", [("info/drug", lambda t: f"dr               {next(counts)} entries\n"),
                                 *SOURCES["kegg_drugs"][1][1:]])
    if whole:
        assert src.fetch(0)[0]
    else:
        with pytest.raises(ValueError, match="1 of 2"):
            src.fetch(0)


@pytest.mark.parametrize("name", CACHED)
def test_kill_while_the_cache_file_is_written(make, name, tmp_path, monkeypatch):
    def killed(path, data):
        with open(path, "wb") as fh:
            fh.write(data[:len(data) // 2])
        raise KeyboardInterrupt
    with monkeypatch.context() as patch:
        patch.setattr(Path, "write_bytes", killed)
        with pytest.raises(KeyboardInterrupt):
            make(name)[0].fetch(0)
    assert make(name)[0].fetch(0)[0]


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
    src, net = make("grls_drugs")
    net.bad, net.bad_at = (500, ""), 4
    with pytest.raises(requests.HTTPError):
        src.run(tmp_path)
    checkpoint = tmp_path / "grls_drugs_checkpoint.json"
    assert json.loads(checkpoint.read_text())["cursor"] == 1
    src, net = make("grls_drugs")
    src.run(tmp_path)
    rows = [json.loads(line) for line in (tmp_path / "grls_drugs.jsonl").read_text().splitlines()]
    assert [r["query_letter"] for r in rows] == ["а"]  # the stub gives one drug for each letter
    assert json.loads(checkpoint.read_text())["cursor"] is None


def test_openfda_asks_with_spaces_and_passes_an_empty_month(make):
    src, net = make("openfda_labels", [])
    net.bad = (404, js({"error": {"code": "NOT_FOUND", "message": "No matches found!"}}))
    assert src.fetch({"part": 1, "skip": 0}) == ([], {"part": 2, "skip": 0})
    assert "effective_time%3A%5B20100101+TO+20100131%5D" in net.urls[0]
    assert len(net.urls) == 1


def test_openfda_partition_over_the_limit_of_the_api_raises(make):
    page = {"meta": {"results": {"total": 25_101}}, "results": [{"set_id": str(i), "id": "", "openfda": {}} for i in range(100)]}
    src, _ = make("openfda_labels", [("", js(page))])
    with pytest.raises(ValueError):
        src.fetch({"part": 5, "skip": 0})


def test_pubchem_compounds_without_synonyms_are_no_failure(make):
    src, net = make("pubchem_compounds")
    net.bad = (404, js({"Fault": {"Code": "PUGREST.NotFound"}}))
    assert src._fetch_synonyms([2244]) == {}


def test_rxnorm_ingredient_without_atc_code(make):
    routes = [SOURCES["rxnorm_drugs"][1][0], ("property.json", "{}")]
    src, _ = make("rxnorm_drugs", routes)
    assert src.fetch(0)[0][0]["atc_codes"] == []


def test_codifa_drug_without_detail_page_keeps_its_name(make):
    src, net = make("codifa_drugs", None)
    net.bad, net.bad_at = (404, HTML), 2
    assert [r["brand_name"] for r in src.fetch(0)[0]] == ["Aspirina"]


def test_atc_group_without_children(make):
    empty = '<a href="./?code=A01A">STOMATOLOGICAL PREPARATIONS</a><a href="./?code=A01">x</a>'
    groups = '<a href="./?code=A01A">STOMATOLOGICAL PREPARATIONS</a><a href="./?code=A01B">EMPTY</a><a href="./?code=A01">x</a>'
    leaf = empty.replace("A01A", "A01B")
    routes = SOURCES["who_atc"][1]
    src, _ = make("who_atc", [("code=A01B", leaf), *routes[:2], ("code=A01", groups), *routes[3:]])
    assert [r["atc_code"] for r in src.fetch(0)[0]] == ["A01AA01"]


def test_atc_tree_without_a_substance_stops(make):
    empty = '<a href="./?code=A01A">STOMATOLOGICAL PREPARATIONS</a><a href="./?code=A01">x</a>'
    src, _ = make("who_atc", [("code=A01A", empty), *SOURCES["who_atc"][1][2:]])
    with pytest.raises(ValueError, match="no substances"):
        src.fetch(0)


@pytest.mark.parametrize("company_type", ["DIN_OWNER", "DIN OWNER"])
def test_health_canada_owner_unit_and_forms(make, company_type):
    """Both spellings of the company type occur in the extracts."""
    tables = list(SOURCES["health_canada_drugs"][0])
    tables[2] = Table(range(18), *[[*row[:4], company_type, *row[5:]] for row in tables[2].rows], header=False)
    src, _ = make("health_canada_drugs", tables=tables)
    first, second = src.fetch(0)[0]
    assert (first["company_name"], first["dosage_forms"]) == ("PFIZER INC", ["SOLUTION"])
    assert (second["company_name"], second["dosage_forms"]) == ("COOLA LLC", ["LOTION", "CREAM"])
    assert second["active_ingredients"][0]["dosage_unit"] == "VIAL"


def test_chembl_flag_that_is_null_is_unknown():
    record = {**dict.fromkeys(SOURCES["chembl_drugs"][0][0].columns), "molecule_synonyms": [], "cross_references": []}
    row = all_sources()["chembl_drugs"]().map_row(record)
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


def one_file_zip(text):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("a.txt", text)
    return buf.getvalue()


def read_text(fh):
    with zipfile.ZipFile(fh) as zf:
        return [{"text": zf.read("a.txt").decode()}]


USER, FIRST, SECOND = map(one_file_zip, ("user", "first", "second"))


def test_two_harvests_at_a_time_keep_the_file_of_the_user(tmp_path):
    path = tmp_path / "x.zip"
    path.write_bytes(USER)

    def read_while_another_harvest_runs(fh):
        assert _checks.read_zip("x", path, lambda: FIRST, read_text) == [{"text": "first"}]
        return read_text(fh)

    assert _checks.read_zip("x", path, lambda: SECOND, read_while_another_harvest_runs) == [{"text": "second"}]
    assert {p.name: p.read_bytes() for p in tmp_path.iterdir()} == {"x.zip": SECOND, "x.zip.old": USER}


def test_a_harvest_that_ends_while_the_saved_file_is_checked_keeps_the_file_of_the_user(tmp_path, monkeypatch):
    path = tmp_path / "x.zip"
    path.write_bytes(USER)
    is_whole = _checks._is_whole_zip

    def check(file):
        whole = is_whole(file)
        monkeypatch.setattr(_checks, "_is_whole_zip", is_whole)
        assert _checks.read_zip("x", path, lambda: FIRST, read_text) == [{"text": "first"}]
        return whole

    monkeypatch.setattr(_checks, "_is_whole_zip", check)
    assert _checks.read_zip("x", path, lambda: SECOND, read_text) == [{"text": "second"}]
    assert {p.name: p.read_bytes() for p in tmp_path.iterdir()} == {"x.zip": SECOND, "x.zip.old": USER}


def test_three_harvests_at_a_time_keep_the_file_of_the_user(tmp_path, monkeypatch):
    path = tmp_path / "x.zip"
    path.write_bytes(USER)
    os.utime(path, (0, 1_700_000_000))
    third = one_file_zip("third")
    copystat = shutil.copystat

    def copy_after_another_harvest(src, dst, **kwargs):
        monkeypatch.setattr(shutil, "copystat", copystat)
        assert _checks.read_zip("x", path, lambda: FIRST, read_text) == [{"text": "first"}]
        copystat(src, dst, **kwargs)

    def read_while_two_harvests_run(fh):
        monkeypatch.setattr(shutil, "copystat", copy_after_another_harvest)
        assert _checks.read_zip("x", path, lambda: SECOND, read_text) == [{"text": "second"}]
        return read_text(fh)

    assert _checks.read_zip("x", path, lambda: third, read_while_two_harvests_run) == [{"text": "third"}]
    assert {p.name: p.read_bytes() for p in tmp_path.iterdir()} == {"x.zip": third, "x.zip.old": USER}
    assert (tmp_path / "x.zip.old").stat().st_mtime == 1_700_000_000


def test_only_an_old_file_and_another_harvest_that_ends_keep_the_file_of_the_user(tmp_path, monkeypatch, caplog):
    path, old = tmp_path / "x.zip", tmp_path / "x.zip.old"
    old.write_bytes(USER)
    exists = Path.exists

    def look(file, **kwargs):
        found = exists(file, **kwargs)
        if file == path:  # the other harvest ends between this look and the next one
            monkeypatch.setattr(Path, "exists", exists)
            path.write_bytes(FIRST)
        return found

    monkeypatch.setattr(Path, "exists", look)
    assert _checks.read_zip("x", path, lambda: SECOND, read_text) == [{"text": "second"}]
    assert {p.name: p.read_bytes() for p in tmp_path.iterdir()} == {"x.zip": SECOND, "x.zip.old": USER}
    assert caplog.text == ""


def test_the_replaced_file_keeps_its_mode(tmp_path):
    path = tmp_path / "x.zip"
    path.write_bytes(USER)
    path.chmod(0o600)
    _checks.read_zip("x", path, lambda: FIRST, read_text)
    assert (tmp_path / "x.zip.old").stat().st_mode & 0o777 == 0o600


def test_the_replaced_file_keeps_its_date(tmp_path):
    path = tmp_path / "x.zip"
    path.write_bytes(USER)
    os.utime(path, (0, 1_700_000_000))
    _checks.read_zip("x", path, lambda: FIRST, read_text)
    assert (tmp_path / "x.zip.old").stat().st_mtime == 1_700_000_000


def test_the_saved_file_stays_when_the_new_one_cannot_take_its_place(tmp_path, monkeypatch, caplog):
    path = tmp_path / "x.zip"
    path.write_bytes(USER)
    replace = os.replace

    def refuse(src, dst):
        if Path(dst) == path and Path(src).name != "x.zip.old":
            raise PermissionError(13, "the file is open in a workbook program")
        replace(src, dst)

    monkeypatch.setattr(os, "replace", refuse)
    assert _checks.read_zip("x", path, lambda: FIRST, read_text) == [{"text": "user"}]
    assert "the file is open in a workbook program" in caplog.text
    assert path.read_bytes() == USER
    assert {p.name for p in tmp_path.iterdir()} <= {"x.zip", "x.zip.old"}


@pytest.mark.parametrize("name, mtime, kept", [("x.zip.part", 0, False), ("x.zip.part", None, True),
                                               (f"x.zip.{'d' * 32}.spare", 0, False),
                                               (f"x.zip.{'d' * 32}.spare", None, True),
                                               ("x.zip.old.part", 0, True)])
def test_the_files_of_a_killed_harvest_are_removed_after_an_hour(tmp_path, name, mtime, kept):
    (tmp_path / name).write_bytes(b"cut")
    if mtime is not None:
        os.utime(tmp_path / name, (mtime, mtime))
    _checks.read_zip("x", tmp_path / "x.zip", lambda: FIRST, read_text)
    assert (tmp_path / name).exists() == kept


def test_only_the_stale_part_files_of_the_same_name_are_removed(tmp_path):
    names = {f"x.zip.{'a' * 32}.part": (0, False), f"x.zip.{'b' * 32}.part": (None, True),
             f"y-x.zip.{'c' * 32}.part": (0, True), "x.zip.mine.part": (0, True)}
    for name, (mtime, _) in names.items():
        (tmp_path / name).write_bytes(b"cut")
        if mtime is not None:
            os.utime(tmp_path / name, (mtime, mtime))
    _checks.read_zip("x", tmp_path / "x.zip", lambda: FIRST, read_text)
    assert {p.name for p in tmp_path.iterdir()} == {"x.zip"} | {n for n, (_, kept) in names.items() if kept}
