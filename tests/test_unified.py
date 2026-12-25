"""The unified build: unknown values, conflicts, the input folder. All rows are invented."""
import json
import time

import pytest
from harvestkit.engine import all_sources
from harvestkit.manifest import why_partial

import pysubstance.harvest  # noqa: F401  registers the sources
from pysubstance import unified


@pytest.fixture
def build(tmp_path):
    def run(**harvests):
        source, out = tmp_path / "in", tmp_path / "out"
        source.mkdir(exist_ok=True)
        for name, rows in harvests.items():
            text = rows if isinstance(rows, str) else "".join(json.dumps(r) + "\n" for r in rows)
            (source / f"{name}.jsonl").write_text(text)
        unified.main(["--input", str(source), "--output", str(out)])
        lines = (out / "unified_drugs.jsonl").read_text().splitlines()
        return {r["inn"]: r for r in map(json.loads, lines)}
    return run


def chembl(name, number=1, **fields):
    return {"chembl_id": f"CHEMBL{number}", "pref_name": name, "atc_classifications": [], "synonyms": [], **fields}


def syn(name):
    return {"name": name, "syn_type": "OTHER", "language": ""}


@pytest.mark.parametrize("given, expected", [
    ({}, None), ({"withdrawn_flag": None}, None),
    ({"withdrawn_flag": False}, None), ({"withdrawn_flag": True}, True),
])
def test_withdrawn_is_null_when_nobody_tells(build, given, expected):
    assert build(chembl_drugs=[chembl("AAA", **given)])["AAA"]["withdrawn"] is expected


@pytest.mark.parametrize("given, expected", [(None, None), (-1, None), (0, None), (1, True)])
def test_only_a_warning_of_chembl_is_a_statement(build, given, expected):
    row = build(chembl_drugs=[chembl("AAA", black_box_warning=given)])["AAA"]
    assert row["black_box_warning"] is expected
    assert row["chembl_flags"] == {"withdrawn_flag": None, "black_box_warning": given}


def test_substance_that_chembl_does_not_have_is_unknown(build):
    row = build(rxnorm_drugs=[{"rxcui": "1", "name": "bbb", "tty": "IN", "atc_codes": []}])["bbb"]
    assert (row["withdrawn"], row["black_box_warning"]) == (None, None)


def test_boxed_warning_of_a_label_wins_and_the_chembl_value_stays_visible(build):
    row = build(chembl_drugs=[chembl("AAA", black_box_warning=0)],
                openfda_labels=[{"generic_name": "", "substance_name": ["AAA"], "boxed_warning": "WARNING"}])["AAA"]
    assert (row["black_box_warning"], row["conflicts"]) == (True, {})
    assert row["chembl_flags"]["black_box_warning"] == 0


def test_label_of_a_combination_warns_about_no_single_substance(build):
    rows = build(chembl_drugs=[chembl("AAA", 1), chembl("BBB", 2)],
                 openfda_labels=[{"generic_name": "", "substance_name": ["AAA", "BBB"], "boxed_warning": "W"}])
    assert [rows[n]["black_box_warning"] for n in ("AAA", "BBB")] == [None, None]


def label(*substances, generic="", number="L1", **fields):
    return {"set_id": number, "substance_name": list(substances) or None, "generic_name": generic,
            "boxed_warning": "WARNING", **fields}


SAFE = {"black_box_warning": 0}

#: Fields of real records: ChEMBL, and the openFDA labels 199ef964 and 009d8b89.
REAL_CHEMBL = [
    chembl("FLUOROURACIL", 185, withdrawn_flag=False, black_box_warning=0),
    chembl("PAROXETINE HYDROCHLORIDE HEMIHYDRATE", 1256912, withdrawn_flag=False, black_box_warning=0)]
REAL_LABELS = [
    label("FLUOROURACIL", generic="FLUOROURACIL", number="199ef964-8a9b-403e-a2ae-759280b3d1d1",
          brand_name="FLUOROURACIL", boxed_warning="WARNING: SERIOUS ADVERSE REACTIONS OR DEATH IN PATIENTS "
                                                   "WITH COMPLETE DPD DEFICIENCY"),
    label("PAROXETINE HYDROCHLORIDE HEMIHYDRATE", generic="PAROXETINE HYDROCHLORIDE HEMIHYDRATE",
          number="009d8b89-eab9-43ba-b077-86bfa993a745", brand_name="Paroxetine",
          boxed_warning="WARNING: SUICIDAL THOUGHTS AND BEHAVIORS")]
PLAIN = {"boxed_warning": ""}


@pytest.fixture
def labels_end(tmp_path):
    """Writes the checkpoint of the labels harvest: at its end, or before it."""
    def write(cursor=None):
        (tmp_path / "in").mkdir(exist_ok=True)
        (tmp_path / "in" / "openfda_labels_checkpoint.json").write_text(json.dumps({"cursor": cursor, "size": 0}))
    return write


@pytest.mark.parametrize("cursor, labels, expected", [
    ("absent", None, None),
    ({"part": 3, "skip": 0}, [], None),  # cut before both labels
    ({"part": 3, "skip": 0}, [{**x, **PLAIN} for x in REAL_LABELS], None),
    (None, [label(generic=""), label("ASPIRIN", **PLAIN)], None),  # complete, but no label joined
    (None, [{**x, **PLAIN} for x in REAL_LABELS], False),
    (None, [{**x, **PLAIN, "set_id": "L2"} for x in REAL_LABELS] + REAL_LABELS, True),
    (None, REAL_LABELS, True),
], ids=["absent", "cut", "cut, joined", "nothing joined", "no warning", "one of two warns", "warning"])
def test_false_needs_a_complete_harvest_and_a_joined_label(build, labels_end, cursor, labels, expected):
    harvests = {"chembl_drugs": REAL_CHEMBL}
    if cursor != "absent":
        labels_end(cursor)
        harvests["openfda_labels"] = labels
    rows = build(**harvests)
    for name in ("FLUOROURACIL", "PAROXETINE HYDROCHLORIDE HEMIHYDRATE"):
        assert (rows[name]["black_box_warning"], rows[name]["withdrawn"]) == (expected, None)
        assert rows[name]["chembl_flags"] == {"withdrawn_flag": False, "black_box_warning": 0}


def test_labels_without_a_checkpoint_are_not_known_to_be_complete(build):
    row = build(chembl_drugs=[chembl("AAA")], openfda_labels=[label("AAA", **PLAIN)])["AAA"]
    assert row["black_box_warning"] is None


def test_a_warning_of_chembl_wins_over_a_label_without_one(build, labels_end):
    labels_end()
    row = build(chembl_drugs=[chembl("AAA", black_box_warning=1)], openfda_labels=[label("AAA", **PLAIN)])["AAA"]
    assert row["black_box_warning"] is True
    assert row["conflicts"]["black_box_warning"] == [
        {"source": "chembl_drugs", "value": True}, {"source": "openfda_labels", "value": False}]


@pytest.mark.parametrize("other", [
    label("PAROXETINE MESYLATE"), label("PAROXETINE", "ASPIRIN"), label("PAROXETINE", "ASPIRIN", **PLAIN)],
    ids=["another salt warns", "a combination warns", "a combination does not warn"])
def test_other_labels_of_the_substance_against_false(build, labels_end, other):
    labels_end()
    name = "PAROXETINE HYDROCHLORIDE"
    row = build(chembl_drugs=[chembl("PAROXETINE", 1), chembl(name, 2)],
                openfda_labels=[label("PAROXETINE HYDROCHLORIDE", **PLAIN), other])
    expected = {"PAROXETINE MESYLATE": (True, None), "PAROXETINE": (None, None)}[other["substance_name"][0]]
    if not other["boxed_warning"]:
        expected = (False, False)
    assert (row["PAROXETINE"]["black_box_warning"], row[name]["black_box_warning"]) == expected


#: Names, flags and synonyms of real ChEMBL records.
DOXYCYCLINE = [chembl("DOXYCYCLINE", 1200699, black_box_warning=0), chembl("DOXYCYCLINE ANHYDROUS", 1433, black_box_warning=1),
               chembl("DOXYCYCLINE HYDROCHLORIDE", 1256723, black_box_warning=0)]
BACITRACIN = [chembl("BACITRACIN", 1200558, black_box_warning=1), chembl("BACITRACIN ZINC", 2096639, black_box_warning=0)]


@pytest.mark.parametrize("rows, warned", [
    (DOXYCYCLINE, "DOXYCYCLINE ANHYDROUS"), (BACITRACIN, "BACITRACIN"),
    ([DOXYCYCLINE[0], chembl("DOXYCYCLINE HYCLATE", 3989740, black_box_warning=1)], "DOXYCYCLINE HYCLATE")])
def test_a_warning_of_chembl_on_another_form_makes_the_flag_unknown(build, labels_end, rows, warned):
    labels_end()
    found = build(chembl_drugs=rows, openfda_labels=[label(r["pref_name"], **PLAIN) for r in rows
                                                     if r["pref_name"] != warned])
    assert found.pop(warned)["black_box_warning"] is True
    assert found
    for row in found.values():
        assert row["black_box_warning"] is None
        assert row["conflicts"]["black_box_warning"] == [{"source": "chembl_drugs", "value": True, "name": warned}]


def test_simple_salts_are_no_forms_of_each_other(build, labels_end):
    labels_end()
    rows = build(chembl_drugs=[chembl("MAGNESIUM SULFATE", 1, black_box_warning=1), chembl("SODIUM CHLORIDE", 2)],
                 openfda_labels=[label("SODIUM CHLORIDE", **PLAIN)])
    assert (rows["SODIUM CHLORIDE"]["black_box_warning"], rows["SODIUM CHLORIDE"]["conflicts"]) == (False, {})


@pytest.mark.parametrize("others", [["DOXYCYCLINE CALCIUM"], ["DOXYCYCLINE CALCIUM", "ASPIRIN"]])
def test_a_warning_under_a_shared_synonym_makes_each_flag_unknown(build, labels_end, others):
    """ChEMBL has Vibramycin as a synonym of doxycycline and of its calcium salt."""
    labels_end()
    names = ["DOXYCYCLINE", *others]
    rows = build(chembl_drugs=[chembl(n, i, synonyms=[syn("Vibramycin")], **SAFE) for i, n in enumerate(names)],
                 openfda_labels=[*(label(n, **PLAIN) for n in names), label("VIBRAMYCIN")])
    for name in names:
        assert rows[name]["black_box_warning"] is None
        assert rows[name]["conflicts"]["black_box_warning"] == [
            {"source": "openfda_labels", "value": True, "name": "VIBRAMYCIN", "labels": ["L1"]}]


def test_a_checkpoint_without_a_cursor_is_not_complete(build, tmp_path):
    (tmp_path / "in").mkdir()
    (tmp_path / "in" / "openfda_labels_checkpoint.json").write_text('{"size": 0}')
    harvests = {"chembl_drugs": REAL_CHEMBL, "openfda_labels": [{**x, **PLAIN} for x in REAL_LABELS]}
    row = build(**harvests)["FLUOROURACIL"]
    assert (row["black_box_warning"], row["incomplete_sources"]["openfda_labels"]) == (None, "cut")


def test_a_label_of_another_salt_without_a_warning_is_no_evidence(build, labels_end):
    labels_end()
    row = build(chembl_drugs=[chembl("PAROXETINE HYDROCHLORIDE")],
                openfda_labels=[label("PAROXETINE MESYLATE", **PLAIN)])["PAROXETINE HYDROCHLORIDE"]
    assert row["black_box_warning"] is None


@pytest.mark.parametrize("found", [
    label("OXYCODONE HYDROCHLORIDE"),
    label(generic="OXYCODONE HYDROCHLORIDE"),
    label("OXYCODONE", generic="OXYCODONE EXTENDED RELEASE"),
    label("OXYCODONE", generic="OxyContin"),
    label(generic="Oxycodone Hydrochloride Tablets, Extended-Release"),
    label("OXYCODONE HYDROCHLORIDE", "OXYCODONE TEREPHTHALATE"),
], ids=lambda f: f"{f['substance_name']} {f['generic_name']}")
def test_warning_on_a_salt_or_a_form_is_of_the_substance(build, found):
    row = build(chembl_drugs=[chembl("OXYCODONE", **SAFE)], openfda_labels=[found])["OXYCODONE"]
    assert (row["black_box_warning"], row["conflicts"]) == (True, {})


def test_label_finds_the_substance_by_its_unii(build):
    row = build(chembl_drugs=[chembl("OXYCODONE", **SAFE)],
                drugbank_open=[{"unii": "CD35PMG570", "name": "Oxycodone"}],
                openfda_labels=[label(unii=["CD35PMG570"])])["OXYCODONE"]
    assert row["black_box_warning"] is True


@pytest.mark.parametrize("inn, found", [
    ("OXYCODONE TEREPHTHALATE", label("OXYCODONE HYDROCHLORIDE")),  # another salt
    ("OXYCODONE HYDROCHLORIDE", label("OXYCODONE")),
    ("TESTOSTERONE", label("TESTOSTERONE UNDECANOATE")),  # an ester
    ("NAPROXEN", label("NAPROXEN", generic="Naproxen and Esomeprazole")),  # the fields differ
    ("NAPROXEN", label("IBUPROFEN", generic="Naproxen")),
])
def test_label_that_is_not_certain_makes_the_flag_unknown(build, inn, found):
    row = build(chembl_drugs=[chembl(inn, **SAFE)], openfda_labels=[found, {**found, "set_id": "L2"}])[inn]
    assert row["black_box_warning"] is None
    name = found["substance_name"][0]
    assert row["conflicts"]["black_box_warning"] == [
        {"source": "openfda_labels", "value": True, "name": name, "labels": ["L1", "L2"]}]


#: The field of real labels that have no name field, cut after the first product.
CLOPIDOGREL = ("Plavix clopidogrel bisulfate clopidogrel bisulfate clopidogrel castor oil hydroxypropyl cellulose mannitol "
               "cellulose, microcrystalline polyethylene glycol 6000 ferric oxide red lactose monohydrate titanium "
               "dioxide triacetin carnauba wax biconvex 75;1171")
THYROID = ("NP Thyroid 120 LEVOTHYROXINE, LIOTHYRONINE CALCIUM STEARATE DEXTROSE MONOHYDRATE MINERAL OIL LEVOTHYROXINE "
           "LEVOTHYROXINE LIOTHYRONINE LIOTHYRONINE BROWN AP;328")


@pytest.mark.parametrize("inn, listed, name", [
    ("CLOPIDOGREL", CLOPIDOGREL, "clopidogrel"),
    ("CLOPIDOGREL BISULFATE", CLOPIDOGREL, "clopidogrel bisulfate"),
    ("LIOTHYRONINE", THYROID, "liothyronine"),
    # It can be an inactive ingredient.
    ("CELLULOSE, MICROCRYSTALLINE", CLOPIDOGREL, "cellulose microcrystalline"),
    ("CALCIUM STEARATE", THYROID, "calcium stearate"),
])
def test_warning_of_a_label_without_a_name_field_makes_the_flag_unknown(build, labels_end, inn, listed, name):
    labels_end()
    plain = label(inn, **PLAIN)
    nameless = [label(number=f"L{i}", spl_product_data_elements=listed) for i in range(12)]
    row = build(chembl_drugs=[chembl(inn, **SAFE)], openfda_labels=[plain, *nameless])[inn]
    assert row["black_box_warning"] is None
    found, = row["conflicts"]["black_box_warning"]
    assert (found["value"], found["source"], found["name"], found["labels"][0]) == (True, "openfda_labels", name, "L0")
    assert len(found["labels"]) == 10


@pytest.mark.parametrize("inn, more", [
    ("CLOPIDOGREL", {**PLAIN, "spl_product_data_elements": CLOPIDOGREL}),  # no warning
    ("FERRIC CITRATE", {"spl_product_data_elements": CLOPIDOGREL}),  # the text has ferric oxide
    ("CLOPIDOGREL", {}),  # a harvest without the field
])
def test_label_without_a_name_field_that_does_not_warn_of_the_substance(build, labels_end, inn, more):
    labels_end()
    row = build(chembl_drugs=[chembl(inn, **SAFE)], openfda_labels=[label(inn, **PLAIN), label(number="L2", **more)])[inn]
    assert (row["black_box_warning"], row["conflicts"]) == (False, {})


@pytest.mark.parametrize("inn, listed", [
    ("CALCIUM", THYROID),
    ("TROMETHAMINE", "Ketorolac Tromethamine ketorolac tromethamine KETOROLAC TROMETHAMINE KETOROLAC"),
])
def test_salt_of_one_word_in_a_label_with_a_warning_is_unknown_without_a_conflict(build, labels_end, inn, listed):
    labels_end()
    row = build(chembl_drugs=[chembl(inn, **SAFE)], openfda_labels=[
        label(inn, **PLAIN), label(number="L2", spl_product_data_elements=listed)])[inn]
    assert (row["black_box_warning"], row["conflicts"]) == (None, {})


def test_warning_of_a_label_without_a_name_field_is_in_doubt_for_the_other_salts(build, labels_end):
    labels_end()
    names = ["CLOPIDOGREL", "CLOPIDOGREL HYDROCHLORIDE"]
    rows = build(chembl_drugs=[chembl(n, i, **SAFE) for i, n in enumerate(names)], openfda_labels=[
        *(label(n, **PLAIN) for n in names), label(number="L2", spl_product_data_elements=CLOPIDOGREL)])
    assert [rows[n]["black_box_warning"] for n in names] == [None, None]


def test_warning_of_a_label_with_a_name_stays_true(build, labels_end):
    labels_end()
    row = build(chembl_drugs=[chembl("CLOPIDOGREL", **SAFE)], openfda_labels=[
        label(number="L2", spl_product_data_elements=CLOPIDOGREL), label("CLOPIDOGREL")])["CLOPIDOGREL"]
    assert (row["black_box_warning"], row["conflicts"]) == (True, {})


@pytest.mark.parametrize("inn", ["CHLORIDE", "SODIUM", "ASPIRIN"])
def test_label_of_another_substance_changes_nothing(build, inn):
    row = build(chembl_drugs=[chembl(inn, **SAFE)], openfda_labels=[label("SODIUM CHLORIDE"), label("IBUPROFEN")])[inn]
    assert (row["black_box_warning"], row["conflicts"]) == (None, {})


@pytest.mark.parametrize("found", [
    label("NAPROXEN SODIUM", "ESOMEPRAZOLE MAGNESIUM", generic="NAPROXEN"),
    label(generic="naproxen sodium and esomeprazole magnesium")])
def test_label_of_two_substances_is_a_combination_of_each(build, found):
    rows = build(chembl_drugs=[chembl("NAPROXEN", 1, **SAFE), chembl("ESOMEPRAZOLE", 2, **SAFE)],
                 openfda_labels=[found])
    for name in ("NAPROXEN", "ESOMEPRAZOLE"):
        assert (rows[name]["black_box_warning"], rows[name]["conflicts"]) == (None, {})
        listed, = rows[name]["combinations"]
        assert (listed["id"], listed["boxed_warning"], len(listed["substances"])) == ("L1", True, 2)


PRODUCTS = {
    "fda_ndc": {"substance_name": "NALOXONE HYDROCHLORIDE; OXYCODONE HYDROCHLORIDE", "brand_name": "B", "product_ndc": "7"},
    "fda_orange_book": {"ingredient": "NALOXONE; OXYCODONE", "trade_name": "B", "appl_no": "7"},
    "ansm_drugs": {"specialite_name": "B", "cis_code": "7", "substances": [
        {"name": "CHLORHYDRATE DE NALOXONE", "nature": "SA", "link": "1"},
        {"name": "NALOXONE", "nature": "FT", "link": "1"}, {"name": "OXYCODONE", "nature": "FT", "link": "2"}]},
    "aemps_drugs": {"vtm": "naloxone + oxycodone", "nombre": "B", "nregistro": "7"},
    "anvisa_drugs": {"principio_ativo": "naloxone, oxycodone", "nome_produto": "B", "numero_registro": "7"},
    "titck_drugs": {"atc_adi": "oxycodone and naloxone", "ilac_adi": "B", "barkod": "7"},
    "cbg_drugs": {"werkzamestoffen": "NALOXONE#OXYCODONE", "productnaam": "B", "registratienummer": "7"},
    "pharmac_drugs": {"chemical": "Oxycodone with naloxone", "brand": "B", "pharmacode": "7"},
    "pmda_drugs": {"nonproprietary_name": "oxycodone/naloxone", "brand_name": "B"},
    "anmat_drugs": {"nombre_generico": "OXYCODONE + NALOXONE", "nombre_comercial": "B", "numero_certificado": "7"},
    "grls_drugs": {"inn_mnn": "Oxycodone+Naloxone", "trade_name": "B", "reg_number": "7"},
    "ema_epar": {"inn_common_name": "oxycodone / naloxone", "medicine_name": "B", "product_number": "7"},
}


@pytest.mark.parametrize("source", PRODUCTS)
def test_product_of_two_substances_is_a_combination_of_each(build, source):
    rows = build(chembl_drugs=[chembl("OXYCODONE", 1), chembl("NALOXONE", 2)], **{source: [PRODUCTS[source]]})
    for row in (rows["OXYCODONE"], rows["NALOXONE"]):
        listed, = row["combinations"]
        assert (listed["source"], listed["brand"], len(listed["substances"])) == (source, "B", 2)
        assert listed.get("id") == (None if source == "pmda_drugs" else "7")
        assert (row["brand_names"], row["country_ids"]) == ([], {})


def test_salt_and_its_active_part_are_one_substance(build):
    row = build(chembl_drugs=[chembl("OXYCODONE")], ansm_drugs=[{
        "specialite_name": "OXYCONTIN", "cis_code": "7", "status": "Autorisation active", "substances": [
            {"name": "CHLORHYDRATE D'OXYCODONE", "nature": "SA", "link": "1"},
            {"name": "OXYCODONE", "nature": "FT", "link": "1"}]}])["OXYCODONE"]
    assert (row["brand_names"], row["country_ids"], row["combinations"]) == (["OXYCONTIN"], {"FR": ["7"]}, [])


def test_the_last_of_two_molecules_with_one_name_fills_the_row(build):
    row, = build(chembl_drugs=[chembl("AAA", 1, withdrawn_flag=True, inchi="InChI=1"),
                               chembl("aaa", 2, withdrawn_flag=False, inchi="")]).values()
    assert (row["inn"], row["chembl_id"], row["withdrawn"], row["inchi"]) == ("aaa", "CHEMBL2", True, None)
    assert row["conflicts"]["chembl_id"] == [
        {"source": "chembl_drugs", "value": "CHEMBL2"}, {"source": "chembl_drugs", "value": "CHEMBL1"}]
    assert row["conflicts"]["inchi"] == [{"source": "chembl_drugs", "value": "InChI=1"}]


def test_chembl_synonyms_are_kept_and_found(build):
    rows = build(chembl_drugs=[chembl("AAA", synonyms=[syn("Alpha")])],
                 rxnorm_drugs=[{"rxcui": "7", "name": "alpha", "tty": "IN", "atc_codes": []}])
    assert set(rows) == {"AAA"}
    assert (rows["AAA"]["synonyms"], rows["AAA"]["rxcui"]) == (["Alpha"], "7")


def test_synonym_of_several_molecules_finds_none_of_them(build):
    rows = build(chembl_drugs=[chembl(n, i, synonyms=[syn("Shared")]) for i, n in enumerate(("AAA", "BBB", "CCC"), 1)],
                 rxnorm_drugs=[{"rxcui": "7", "name": "shared", "tty": "IN", "atc_codes": []}])
    assert {n: r["rxcui"] for n, r in rows.items()} == {"AAA": None, "BBB": None, "CCC": None, "shared": "7"}
    assert [c["shared_with"] for c in rows["AAA"]["conflicts"]["synonyms"]] == ["BBB", "CCC"]
    assert [c["shared_with"] for c in rows["CCC"]["conflicts"]["synonyms"]] == ["AAA"]


def test_name_wins_over_a_synonym_of_an_earlier_molecule(build):
    rows = build(chembl_drugs=[chembl("AAA", 1, synonyms=[syn("BBB")]), chembl("BBB", 2)],
                 rxnorm_drugs=[{"rxcui": "7", "name": "bbb", "tty": "IN", "atc_codes": []}])
    assert (rows["AAA"]["rxcui"], rows["BBB"]["rxcui"]) == (None, "7")
    assert rows["AAA"]["conflicts"]["synonyms"] == [
        {"source": "chembl_drugs", "value": "BBB", "shared_with": "BBB"}]


def test_different_identifiers_and_codes_stay_visible(build):
    row = build(chembl_drugs=[chembl("AAA", atc_classifications=["A01AA01"], synonyms=[syn("Alpha")])],
                rxnorm_drugs=[{"rxcui": "1", "name": "aaa", "tty": "IN", "atc_codes": ["A01AA01", "B01AA02"]},
                              {"rxcui": "2", "name": "alpha", "tty": "PIN", "atc_codes": ["C01AA03"]}],
                who_atc=[{"atc_code": "C01AA03", "name": "aaa"}],
                kegg_drugs=[{"kegg_id": "D1", "names": ["Aaa"], "formula": ""},
                            {"kegg_id": "D2", "names": ["Aaa"], "formula": "H2O"}])["AAA"]
    assert (row["rxcui"], row["kegg_id"], row["molecular_formula"]) == ("1", "D1", None)
    assert row["atc_codes"] == ["A01AA01", "C01AA03"]
    assert {f: [c["value"] for c in found] for f, found in row["conflicts"].items()} == {
        "rxcui": ["1", "2"], "kegg_id": ["D1", "D2"], "atc_codes": ["B01AA02"],
        "molecular_formula": ["H2O"]}


ASPIRIN = chembl("ASPIRIN", 25, synonyms=[syn("Acetylsalicylic acid"), syn("Acetyl salicylate")])
#: For each source, the record with the name of the row, and one with a synonym of it.
OWN_AND_SYNONYM = {
    "rxnorm_drugs": [{"rxcui": "1191", "name": "aspirin", "tty": "IN", "atc_codes": ["N02BA01"]},
                     {"rxcui": "91101", "name": "acetyl salicylate", "tty": "IN", "atc_codes": ["A01AD05"]}],
    "kegg_drugs": [{"kegg_id": "D00109", "names": ["Aspirin"], "formula": "C9H8O4"},
                   {"kegg_id": "D2", "names": ["Acetyl salicylate"], "formula": "C9H7O4"}],
    "who_atc": [{"atc_code": "N02BA01", "name": "aspirin", "level4_code": "N02BA"},
                {"atc_code": "B01AC06", "name": "acetylsalicylic acid", "level4_code": "B01AC"}],
    "ema_epar": [{"inn_common_name": "aspirin", "atc_code": "N02BA01"},
                 {"inn_common_name": "acetylsalicylic acid", "atc_code": "B01AC06"}],
    "tripsit_drugs": [{"pretty_name": "Aspirin", "summary": "own"},
                      {"pretty_name": "Acetylsalicylic acid", "summary": "synonym"}],
    "erowid_substances": [{"name": "Aspirin", "family": "own", "description": "own"},
                          {"name": "Acetylsalicylic acid", "family": "synonym", "description": "synonym"}],
    "wiktionary_pronunciations": [{"term": "aspirin", "language": "en", "ipa": ["own"]},
                                  {"term": "acetylsalicylic acid", "language": "en", "ipa": ["synonym"]}],
    "cmu_pronunciations": [{"term": "aspirin", "arpabet": "own"},
                           {"term": "acetylsalicylic acid", "arpabet": "synonym"}],
}
OWN = {
    "rxnorm_drugs": {"rxcui": "1191", "atc_codes": ["N02BA01"]},
    "kegg_drugs": {"kegg_id": "D00109", "molecular_formula": "C9H8O4"},
    "who_atc": {"atc_codes": ["N02BA01"]},
    "ema_epar": {"atc_codes": ["N02BA01"]},
    "tripsit_drugs": {"tripsit_summary": "own"},
    "erowid_substances": {"tripsit_summary": "own"},
    "wiktionary_pronunciations": {"ipa": {"en": ["own"]}},
    "cmu_pronunciations": {"arpabet": "own"},
}


@pytest.mark.parametrize("order", [1, -1], ids=["own first", "synonym first"])
@pytest.mark.parametrize("source", OWN)
def test_the_record_with_the_name_of_the_row_wins_over_a_synonym(build, source, order):
    row, = build(chembl_drugs=[ASPIRIN], **{source: OWN_AND_SYNONYM[source][::order]}).values()
    assert {field: row[field] for field in OWN[source]} == OWN[source]
    if source == "who_atc":
        assert row["atc_hierarchy"]["level4"]["code"] == "N02BA"
    if source == "erowid_substances":
        assert row["categories"][0] == "own"
    lost = {"rxnorm_drugs": {"rxcui": "91101", "atc_codes": "A01AD05"},
            "kegg_drugs": {"kegg_id": "D2", "molecular_formula": "C9H7O4"},
            "who_atc": {"atc_codes": "B01AC06"}, "ema_epar": {"atc_codes": "B01AC06"},
            "tripsit_drugs": {"tripsit_summary": "synonym"}}
    for field, value in lost.get(source, {}).items():
        assert value in [c["value"] for c in row["conflicts"][field]]


@pytest.mark.parametrize("with_own", [False, True])
def test_a_pronunciation_stays_at_its_word(build, with_own):
    sources = ("wiktionary_pronunciations", "cmu_pronunciations")
    row, = build(chembl_drugs=[ASPIRIN], **{s: OWN_AND_SYNONYM[s][0 if with_own else 1:] for s in sources}).values()
    assert (row["ipa"], row["arpabet"]) == (({"en": ["own"]}, "own") if with_own else ({}, None))
    assert row["synonym_pronunciations"] == {
        "acetylsalicylic acid": {"ipa": {"en": ["synonym"]}, "arpabet": "synonym"}}
    assert row["conflicts"] == {}


def test_a_code_under_the_name_of_the_row_wins_over_an_earlier_source(build):
    row, = build(chembl_drugs=[ASPIRIN], rxnorm_drugs=OWN_AND_SYNONYM["rxnorm_drugs"][1:],
                 who_atc=OWN_AND_SYNONYM["who_atc"][:1]).values()
    assert row["atc_codes"] == ["N02BA01"]
    assert row["conflicts"]["atc_codes"] == [{"source": "rxnorm_drugs", "value": "A01AD05"}]


def test_records_under_a_synonym_fill_an_empty_row(build):
    codes = ["A01AD05", "B01AC06", "N02BA01"]
    row, = build(chembl_drugs=[ASPIRIN], rxnorm_drugs=[{"rxcui": "91101", "name": "acetyl salicylate", "tty": "IN"}],
                 who_atc=[{"atc_code": c, "name": "acetylsalicylic acid", "level4_code": c[:5]} for c in codes]).values()
    assert (row["rxcui"], row["atc_codes"], row["conflicts"]) == ("91101", codes, {})
    assert row["atc_hierarchy"]["level4"]["code"] == "A01AD"


@pytest.mark.parametrize("order", [1, -1])
def test_kegg_id_and_formula_come_from_one_record(build, order):
    own, other = OWN_AND_SYNONYM["kegg_drugs"]
    row, = build(chembl_drugs=[ASPIRIN], kegg_drugs=[{**own, "formula": ""}, other][::order]).values()
    assert (row["kegg_id"], row["molecular_formula"]) == ("D00109", None)
    assert [c["value"] for c in row["conflicts"]["molecular_formula"]] == ["C9H7O4"]


def test_a_kegg_record_goes_to_the_row_that_has_its_name(build):
    rows = build(chembl_drugs=[ASPIRIN, chembl("SALICYLATE", 2)],
                 kegg_drugs=[{"kegg_id": "D1", "names": ["Acetyl salicylate", "Salicylate"], "formula": "X"}])
    assert (rows["ASPIRIN"]["kegg_id"], rows["SALICYLATE"]["kegg_id"]) == (None, "D1")


def test_status_of_a_registry_is_kept(build):
    row = build(chembl_drugs=[chembl("AAA")],
                ema_epar=[{"inn_common_name": "aaa", "product_number": "EMEA/1", "authorisation_status": "Refused"}],
                fda_orange_book=[{"ingredient": "AAA", "appl_no": "N1", "drug_type": t} for t in ("RX", "DISCN")])["AAA"]
    assert row["country_ids"] == {"EU": ["EMEA/1"], "US": ["N1"]}
    assert row["country_status"] == {"EU": {"EMEA/1": ["Refused"]}, "US": {"N1": ["RX", "DISCN"]}}


def test_row_without_conflict_has_an_empty_object(build):
    row = build(chembl_drugs=[chembl("AAA")])["AAA"]
    assert row["conflicts"] == {} and "_origin" not in row


def test_damaged_lines_are_skipped_and_counted(build, tmp_path, capsys):
    (tmp_path / "in").mkdir()
    (tmp_path / "in" / "chembl_drugs.jsonl").write_bytes(
        json.dumps(chembl("AAA")).encode() + b'\n[1]\n{"chembl_id": "X", "pref_name": "B\xffB"}\n{"chembl_id": "CH')
    rows = build()
    assert set(rows) == {"AAA", "B\ufffdB"}
    assert rows["AAA"]["incomplete_sources"]["chembl_drugs"] == "damaged"
    manifest = json.loads((tmp_path / "out" / "unified_drugs.manifest.json").read_text())
    assert manifest["damaged_lines"] == {"chembl_drugs": {"skipped_lines": 2, "lines_with_replaced_bytes": 1}}
    assert "chembl_drugs.jsonl: 2 lines skipped" in capsys.readouterr().err


def test_a_damaged_labels_file_does_not_say_that_there_is_no_warning(build, labels_end):
    labels_end()
    text = json.dumps(label("AAA", **PLAIN)) + '\n{"set_id": "L2", "substance_na'
    assert build(chembl_drugs=[chembl("AAA")], openfda_labels=text)["AAA"]["black_box_warning"] is None


@pytest.mark.parametrize("checkpoint", ['{"cursor": 100, "total": 1, "added": 1}', '{"size": 0}', '{"cur'])
def test_a_cut_harvest_is_used_and_marked(build, tmp_path, capsys, checkpoint):
    (tmp_path / "in").mkdir()
    path = tmp_path / "in" / "chembl_drugs_checkpoint.json"
    path.write_text(checkpoint)
    assert build(chembl_drugs=[chembl("AAA")])["AAA"]["incomplete_sources"]["chembl_drugs"] == "cut"
    assert "chembl_drugs: the harvest did not reach its end" in capsys.readouterr().err
    manifest = json.loads((tmp_path / "out" / "unified_drugs.manifest.json").read_text())
    assert (manifest["complete"], manifest["incomplete_sources"]["chembl_drugs"]) == (False, "cut")
    path.write_text('{"cursor": null, "total": 1, "added": 1, "size": 0}')
    assert "chembl_drugs" not in build()["AAA"]["incomplete_sources"]


#: The files that this package does not harvest.
OPTIONAL = ("tripsit_drugs", "erowid_substances", "wiktionary_pronunciations", "cmu_pronunciations")


def test_absent_harvests_are_named(build, tmp_path):
    for name in ("chembl_drugs", "openfda_labels"):
        checkpoint(tmp_path / "in", name)
    row = build(chembl_drugs=[chembl("AAA")], openfda_labels=[label(), label("ZZZ")])["AAA"]
    manifest = json.loads((tmp_path / "out" / "unified_drugs.manifest.json").read_text())
    assert row["incomplete_sources"] == manifest["incomplete_sources"] == {
        n: "absent" for n in unified.SOURCES if n not in ("chembl_drugs", "openfda_labels", *OPTIONAL)}
    assert manifest["rows"] == 1
    assert (manifest["boxed_warning_labels_without_a_name"], manifest["boxed_warning_labels_of_no_row"]) == (1, 1)


def test_a_label_with_ingredients_is_not_one_without_a_name(build, tmp_path):
    build(chembl_drugs=[chembl("CLOPIDOGREL")], openfda_labels=[
        label(spl_product_data_elements=CLOPIDOGREL), label(spl_product_data_elements="ZZZ"), label()])
    manifest = json.loads((tmp_path / "out" / "unified_drugs.manifest.json").read_text())
    assert (manifest["boxed_warning_labels_without_a_name"], manifest["boxed_warning_labels_of_no_row"]) == (1, 1)


def test_whole_build_is_marked_complete(build, tmp_path):
    for name in unified.SOURCES:
        checkpoint(tmp_path / "in", name)
    row = build(**{n: [] for n in unified.SOURCES if n != "chembl_drugs"}, chembl_drugs=[chembl("AAA")])["AAA"]
    assert row["incomplete_sources"] == {}
    assert json.loads((tmp_path / "out" / "unified_drugs.manifest.json").read_text())["complete"] is True


def test_folder_without_a_harvest_gives_an_empty_table(build, tmp_path):
    assert build() == {}
    assert json.loads((tmp_path / "out" / "unified_drugs.manifest.json").read_text())["rows"] == 0


def test_input_is_the_default_folder_also_with_an_output(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    default, out = tmp_path / ".cache" / "metadatarr" / "scrapers", tmp_path / "out"
    for folder, name in ((default, "AAA"), (out, "BBB")):
        folder.mkdir(parents=True)
        (folder / "chembl_drugs.jsonl").write_text(json.dumps(chembl(name)) + "\n")
    unified.main(["--output", str(out)])
    assert json.loads((out / "unified_drugs.jsonl").read_text())["inn"] == "AAA"


def test_ema_combination_has_a_row_and_stands_at_its_substances(build):
    rows = build(chembl_drugs=[chembl("OXYCODONE", 1), chembl("NALOXONE", 2)], ema_epar=[PRODUCTS["ema_epar"]])
    assert set(rows) == {"OXYCODONE", "NALOXONE", "oxycodone / naloxone"}
    assert rows["oxycodone / naloxone"]["country_ids"] == {"EU": ["7"]}
    for name in ("OXYCODONE", "NALOXONE"):
        assert rows[name]["country_ids"] == {}
        assert [c["id"] for c in rows[name]["combinations"]] == ["7"]


def test_brand_of_a_label_goes_to_the_row_of_its_generic_name(build):
    rows = build(chembl_drugs=[chembl("OXYCODONE", 1), chembl("OXYCODONE HYDROCHLORIDE", 2), chembl("NAPROXEN", 3)],
                 openfda_labels=[
                     label("OXYCODONE TEREPHTHALATE", generic="Oxycodone", brand_name="A"),
                     label("OXYCODONE HYDROCHLORIDE", generic="Oxycodone", brand_name="B"),
                     label("NAPROXEN", "ESOMEPRAZOLE", generic="Naproxen", brand_name="C"),
                     {**label(), "substance_name": "NAPROXEN", "brand_name": "D"}])
    assert {n: r["brand_names"] for n, r in rows.items()} == {
        "OXYCODONE": ["A", "B"], "OXYCODONE HYDROCHLORIDE": ["B"], "NAPROXEN": ["D"]}


def test_each_name_of_one_substance_is_tried(build):
    rows = build(chembl_drugs=[chembl("OXYCODONE TEREPHTHALATE", 1), chembl("NAPROXEN, DRIED", 2)],
                 fda_ndc=[{"substance_name": "OXYCODONE HYDROCHLORIDE; OXYCODONE TEREPHTHALATE", "brand_name": "A"}],
                 anvisa_drugs=[{"principio_ativo": "naproxen, dried", "nome_produto": "B"}])
    assert [r["brand_names"] for r in rows.values()] == [["A"], ["B"]]


@pytest.mark.parametrize("substances", [["CHLORHYDRATE D'OXYCODONE", "OXYCODONE"],
                                        [{"name": "CHLORHYDRATE D'OXYCODONE"}, {"name": "OXYCODONE"}]])
def test_ansm_harvest_without_link_numbers(build, substances):
    row = build(chembl_drugs=[chembl("OXYCODONE")], ansm_drugs=[
        {"specialite_name": "OXYCONTIN", "cis_code": "7", "substances": substances}])["OXYCODONE"]
    assert (row["brand_names"], row["country_ids"]) == (["OXYCONTIN"], {"FR": ["7"]})


@pytest.mark.parametrize("atc", ["N02AA55", "N02AA55 - Oxycodone and naloxone"])
def test_dutch_combination_joins_the_row_of_its_atc_code_only(build, atc):
    rows = build(chembl_drugs=[chembl("OXYCODONE", atc_classifications=["N02AA55"])],
                 who_atc=[{"atc_code": "N02AA55", "name": "oxycodone and naloxone"}],
                 cbg_drugs=[{**PRODUCTS["cbg_drugs"], "atc": atc}])
    assert (rows["OXYCODONE"]["brand_names"], rows["oxycodone and naloxone"]["brand_names"]) == ([], ["B"])


def test_the_last_summary_and_the_first_alias_of_tripsit_stay(build):
    row = {"properties": {"summary": "one"}, "aliases": ["Shared"]}
    rows = build(tripsit_drugs=[{**row, "pretty_name": "AAA"}, {**row, "pretty_name": "BBB"},
                                {"pretty_name": "AAA", "summary": "two"}],
                 cmu_pronunciations=[{"term": "shared", "arpabet": "X"}])
    assert rows["AAA"]["tripsit_summary"] == "two"
    assert [r["synonym_pronunciations"] for r in rows.values()] == [{"shared": {"arpabet": "X"}}, {}]
    assert [c["value"] for c in rows["AAA"]["conflicts"]["tripsit_summary"]] == ["two", "one"]


def test_joining_long_label_names_is_fast():
    """Each group of words of a name is looked up. A full harvest has some 250,000 labels."""
    canonical = {f"drug{i}": unified._empty_entry(f"DRUG{i}") for i in range(2000)}
    warnings = unified._Warnings(canonical, {}, {})
    start = time.perf_counter()
    for i in range(20_000):
        warnings.add({"substance_name": [f"DRUG{i % 2000} a b c d e f g h N{i}"], "boxed_warning": ""})
    listed = " ".join(f"DRUG{i} a b c d e f g h" for i in range(200))
    for i in range(2_000):
        warnings.add({"boxed_warning": "W", "set_id": str(i), "spl_product_data_elements": f"{listed} N{i}"})
    assert time.perf_counter() - start < 30


def test_swiss_product_joins_by_its_atc_code(build):
    row = build(chembl_drugs=[chembl("AAA", atc_classifications=["N02BE01"])], swissmedic_drugs=[
        {"zulassungsnummer": "7", "bezeichnung": "B", "heilmittelcode": "Synthetikum", "atc_code": "N02BE01",
         "wirkstoffe": "aaa"}])["AAA"]
    assert row["country_ids"] == {"CH": ["7"]}


#: Substances and ATC codes of the Swissmedic list.
@pytest.mark.parametrize("substances, code, molecules, joined", [
    ("leflunomidum", "L04AK01", {"LEFLUNOMIDE": ["L04AK01"]}, "LEFLUNOMIDE"),
    ("oxycodoni hydrochloridum", "N02AA05", {"OXYCODONE": ["N02AA05"]}, "OXYCODONE"),
    ("acidum tranexamicum", "B02AA02", {"TRANEXAMIC ACID": ["B02AA02"]}, "TRANEXAMIC ACID"),
    ("natrii valproas", "N03AG01", {"VALPROIC ACID": ["N03AG01"]}, "VALPROIC ACID"),
    # Two rows share the code: a salt and its substance, two salts, two substances.
    ("olanzapinum", "N05AH03", {"OLANZAPINE PAMOATE": ["N05AH03"], "OLANZAPINE": ["N05AH03"]}, "OLANZAPINE"),
    ("morphinum", "N02AA01", {"MORPHINE SULFATE": ["N02AA01"], "MORPHINE HYDROCHLORIDE": ["N02AA01"]}, None),
    ("epoetinum beta", "B03XA01", {"EPOETIN ALFA": ["B03XA01"], "EPOETIN BETA": ["B03XA01"]}, "EPOETIN BETA"),
    # The code is of a group, and ChEMBL has it at one member.
    ("epoetinum alfa", "B03XA01", {"EPOETIN BETA": ["B03XA01"]}, None),
    ("bupivacaini hydrochloridum", "N01BB10", {"LEVOBUPIVACAINE": ["N01BB10"]}, None),
    # The code of a combination can also stand at one of its substances.
    ("oxycodoni hydrochloridum, naloxoni hydrochloridum anhydricum", "N02AA55", {"OXYCODONE": ["N02AA55"]}, None),
    ("natrii hyaluronas, sulfadiazinum argenticum", "D06BA51", {"SULFADIAZINE, SILVER": ["D06BA51"]}, None),
    ("rocuronii bromidum", "M03AC09", {"ROCURONIUM BROMIDE": ["M03AC09"]}, "ROCURONIUM BROMIDE"),
    # The row of the salt itself comes first, with or without the code.
    ("oxycodoni hydrochloridum", "N02AA05", {"OXYCODONE": ["N02AA05"], "OXYCODONE HYDROCHLORIDE": []},
     "OXYCODONE HYDROCHLORIDE"),
    ("diclofenacum epolaminum", "M02AA15", {"DICLOFENAC": ["M02AA15"], "DICLOFENAC EPOLAMINE": []},
     "DICLOFENAC EPOLAMINE"),
    ("acidum mycophenolicum", "", {"MYCOPHENOLIC ACID": ["L04AA06"]}, "MYCOPHENOLIC ACID"),
    ("mofetili mycophenolas", "L04AA06", {"MYCOPHENOLIC ACID": ["L04AA06"]}, None),
    ("dikalii clorazepas", "N05BA05", {"CLORAZEPIC ACID": ["N05BA05"]}, "CLORAZEPIC ACID"),
    ("natrii picosulfas monohydricus", "A06AB08", {"SODIUM PICOSULFATE": ["A06AB08"]}, "SODIUM PICOSULFATE"),
    ("kalii chloridum", "A12BA01", {"POTASSIUM CHLORIDE": ["A12BA01"]}, "POTASSIUM CHLORIDE"),
    ("trospii chloridum", "G04BD09", {"TROSPIUM CHLORIDE": ["G04BD09"]}, "TROSPIUM CHLORIDE"),
    ("somatropinum ADNr", "H01AC01", {"SOMATROPIN": ["H01AC01"]}, "SOMATROPIN"),
    ("dimethylis fumaras", "L04AX07", {"DIMETHYL FUMARATE": ["L04AX07"]}, "DIMETHYL FUMARATE"),
    ("insulinum lisprum", "A10AB04", {"INSULIN LISPRO": ["A10AB04"]}, "INSULIN LISPRO"),
    ("mesnum", "V03AF01", {"MESNA": ["V03AF01"]}, "MESNA"),
    ("gonadotrophinum chorionicum", "G03GA01", {"GONADOTROPIN, CHORIONIC": ["G03GA01"]}, "GONADOTROPIN, CHORIONIC"),
    ("dexamethasoni dihydrogenophosphas", "H02AB02", {"DEXAMETHASONE": ["H02AB02"]}, "DEXAMETHASONE"),
    # The list has old codes. Only a code of the same main group is one of the substance.
    ("everolimusum", "L01XE10", {"EVEROLIMUS": ["L01EG02"]}, "EVEROLIMUS"),
    ("hydrochlorothiazidum", "C09DA08", {"HYDROCHLOROTHIAZIDE": ["C03AA03"]}, None),
    # The code stands at another substance: Lisdexamfetamin-Mepha (70022), Tetralysal (56853), Locoid (36481).
    ("dexamfetaminum", "N06BA12", {"DEXAMFETAMINE": ["N06BA02"], "LISDEXAMFETAMINE": ["N06BA12"]}, None),
    ("tetracyclinum", "J01AA04", {"TETRACYCLINE": ["J01AA07"], "LYMECYCLINE": ["J01AA04"]}, None),
    ("hydrocortisonum", "D07AB02", {"HYDROCORTISONE": ["D07AA02"], "HYDROCORTISONE BUTYRATE": ["D07AB02"]}, None),
    # The row of another salt, or of a relative.
    ("protamini hydrochloridum", "V03AB14", {"PROTAMINE SULFATE": ["V03AB14"]}, None),
    ("sunitinibum", "L01EX01", {"SUNITINIB MALATE": ["L01EX01"]}, None),
    ("almotriptani maleas", "N02CC05", {"ALMOTRIPTAN MALATE": ["N02CC05"]}, None),
    ("dinatrii undecylenamidi monoethanolamidi sulfosuccinas", "D01AE04", {"UNDECYLENIC ACID": ["D01AE04"]}, None),
    ("diamorphinum", "N07BC06", {"MORPHINE": ["N07BC06"]}, None),
    ("iodum", "V08AB10", {"IOMEPROL": ["V08AB10"]}, None),
    ("", "", {"AAA": []}, None),
    ("", "J06AA03", {"AAA": ["J06AA03"]}, None),
    (None, None, {"AAA": []}, None),
])
def test_swiss_substance_must_be_that_of_the_row(build, substances, code, molecules, joined):
    rows = build(chembl_drugs=[chembl(n, i, atc_classifications=c) for i, (n, c) in enumerate(molecules.items())],
                 swissmedic_drugs=[{"zulassungsnummer": "7", "bezeichnung": "B", "atc_code": code,
                                    "wirkstoffe": substances}])
    assert {n: r["country_ids"] for n, r in rows.items()} == {n: {"CH": ["7"]} if n == joined else {} for n in rows}


def test_swiss_product_does_not_join_another_ester_that_has_the_name_of_the_parent(build):
    rows = build(chembl_drugs=[chembl("NANDROLONE CYCLOTATE", atc_classifications=["A14AB01"], synonyms=[syn("Nandrolone")])],
                 swissmedic_drugs=[{"zulassungsnummer": "7", "bezeichnung": "B", "atc_code": "A14AB01",
                                    "wirkstoffe": "nandroloni decanoas"}])
    assert rows["NANDROLONE CYCLOTATE"]["country_ids"] == {}


def test_one_substance_with_the_code_of_a_combination_joins_no_row(build):
    rows = build(chembl_drugs=[chembl("OXYCODONE", atc_classifications=["N02AA05"])],
                 who_atc=[{"atc_code": "N02AA55", "name": "oxycodone and naloxone"}],
                 swissmedic_drugs=[{"zulassungsnummer": "7", "bezeichnung": "B", "atc_code": "N02AA55",
                                    "wirkstoffe": "oxycodoni hydrochloridum"}])
    assert [r["country_ids"] for r in rows.values()] == [{}, {}]


def test_swiss_product_does_not_join_a_salt_that_has_its_name_as_a_synonym(build):
    row = build(chembl_drugs=[chembl("DIACETYLMORPHINE HYDROCHLORIDE", atc_classifications=["N07BC06"],
                                     synonyms=[syn("Diamorphine")])],
                swissmedic_drugs=[{"zulassungsnummer": "7", "bezeichnung": "B", "atc_code": "N07BC06",
                                   "wirkstoffe": "diamorphinum"}])["DIACETYLMORPHINE HYDROCHLORIDE"]
    assert row["country_ids"] == {}


@pytest.mark.parametrize("inn, synonym, code, substance", [
    ("ALBUTEROL", "Salbutamol", "R03AC02", "salbutamolum"),
    ("SODIUM IODIDE I 123", "Sodium iodide (123I)", "V09FX02", "natrii iodidum(123-I)"),
])
def test_swiss_product_joins_by_a_synonym_of_the_row(build, inn, synonym, code, substance):
    row = build(chembl_drugs=[chembl(inn, atc_classifications=[code], synonyms=[syn(synonym)])],
                swissmedic_drugs=[{"zulassungsnummer": "7", "bezeichnung": "B", "atc_code": code,
                                   "wirkstoffe": substance}])[inn]
    assert (row["country_ids"], row["brand_names"]) == ({"CH": ["7"]}, ["B"])


def test_the_name_of_a_metal_is_not_that_of_each_salt(build):
    rows = build(chembl_drugs=[chembl("MAGNESIUM OXIDE", atc_classifications=["A06AD02"], synonyms=[syn("Magnesia")])],
                 swissmedic_drugs=[{"zulassungsnummer": "7", "bezeichnung": "B", "atc_code": "A06AD02",
                                    "wirkstoffe": "magnesii hydroxidum"}])
    assert rows["MAGNESIUM OXIDE"]["country_ids"] == {}


def test_swiss_combination_joins_the_row_of_its_atc_code(build):
    rows = build(chembl_drugs=[chembl("OXYCODONE", atc_classifications=["N02AA55"])],
                 who_atc=[{"atc_code": "N02AA55", "name": "oxycodone and naloxone"}],
                 swissmedic_drugs=[{"zulassungsnummer": "7", "bezeichnung": "B", "atc_code": "N02AA55",
                                    "wirkstoffe": "oxycodoni hydrochloridum, naloxoni hydrochloridum anhydricum"}])
    assert (rows["OXYCODONE"]["country_ids"], rows["oxycodone and naloxone"]["country_ids"]) == ({}, {"CH": ["7"]})


def test_older_swiss_harvest_without_an_atc_code_still_builds(build):
    row = build(chembl_drugs=[chembl("AAA")], swissmedic_drugs=[
        {"zulassungsnummer": "7", "bezeichnung": "B", "heilmittelcode": "Synthetikum"}])["AAA"]
    assert row["country_ids"] == {}


#: Substance names, ATC fields and ChEMBL codes of real records.
@pytest.mark.parametrize("substance, atc, molecules, joined", [
    ("PEMETREXED DINATRIUM 2,5-WATER", "L01BA04 - Pemetrexed", {"PEMETREXED": ["L01BA04"]}, "PEMETREXED"),
    ("METHOTREXAAT DINATRIUM", "L01BA01 - Methotrexate#L04AX03 - Methotrexate",
     {"METHOTREXATE": ["L01BA01", "L04AX03"]}, "METHOTREXATE"),
    ("FLUDARABINEFOSFAAT", "L01BB05 - Fludarabine", {"FLUDARABINE PHOSPHATE": ["L01BB05"]}, "FLUDARABINE PHOSPHATE"),
    # Two substances share the code: only the one that the registry names gets the product.
    ("ACETYLSALICYLZUUR", "B01AC06 - Acetylsalicylic Acid",
     {"ACETYLSALICYLIC ACID": ["B01AC06"], "ASPIRIN DL-LYSINE": ["B01AC06"]}, "ACETYLSALICYLIC ACID"),
    ("X", "B01AC06", {"ASPIRIN": ["B01AC06"], "ASPIRIN DL-LYSINE": ["B01AC06"]}, None),
    ("PARACETAMOLUM", "N02BE01", {"PARACETAMOL": ["N02BE01"]}, "PARACETAMOL"),
    # The code is of a group, and ChEMBL has it at one member.
    ("EPOËTINE ALFA", "B03XA01 - Erythropoietin", {"EPOETIN BETA": ["B03XA01"]}, None),
    # The registry has no code for the substance and uses that of a relative.
    ("DIAMORFINE", "N02AA01 - Morphine", {"MORPHINE": ["N02AA01"]}, None),
    ("FOSAPREPITANTDIMEGLUMINE", "A04AD12 - Aprepitant", {"APREPITANT": ["A04AD12"]}, None),
    ("OPICAPON", "N07BA04 - Cytisinicline", {"CYTISINICLINE": ["N07BA04"]}, None),
    # Dutch and English spelling.
    ("CALCIUMFOLINAAT 5-WATER", "V03AF03 - Calcium Folinate", {"CALCIUM FOLINATE": ["V03AF03"]}, "CALCIUM FOLINATE"),
    ("MORFINESULFAAT 5-WATER", "N02AA01 - Morphine", {"MORPHINE": ["N02AA01"]}, "MORPHINE"),
    ("FENYTOÏNE NATRIUM", "N03AB02 - Phenytoin", {"PHENYTOIN": ["N03AB02"]}, "PHENYTOIN"),
    ("NATRIUMIBANDRONAAT 1-WATER", "M05BA06 - Ibandronic Acid", {"IBANDRONIC ACID": ["M05BA06"]}, "IBANDRONIC ACID"),
    ("BROOMHEXINEHYDROCHLORIDE", "R05CB02 - Bromhexine", {"BROMHEXINE": ["R05CB02"]}, "BROMHEXINE"),
    # The second code is not that of the substance.
    ("PREDNISOLON", "H02AB06 - Prednisolone#S01BA03 - Cortisone",
     {"PREDNISOLONE": ["H02AB06"], "CORTISONE": ["S01BA03"]}, "PREDNISOLONE"),
    # The row of the salt itself comes first, with or without the code.
    ("HYDROCORTISONBUTYRAAT", "D07AA02 - Hydrocortisone#D07AB02 - Hydrocortisone Butyrate",
     {"HYDROCORTISONE": ["D07AA02"], "HYDROCORTISONE BUTYRATE": ["D07AB02"]}, "HYDROCORTISONE BUTYRATE"),
    ("AMLODIPINEBESILAAT", "C08CA01 - Amlodipine", {"AMLODIPINE": ["C08CA01"], "AMLODIPINE BESYLATE": []},
     "AMLODIPINE BESYLATE"),
    ("MYCOFENOLAATMOFETIL", "L04AA06 - Mycophenolic Acid",
     {"MYCOPHENOLIC ACID": ["L04AA06"], "MYCOPHENOLATE MOFETIL": []}, "MYCOPHENOLATE MOFETIL"),
    ("DIAMORFINE", "N02AA01 - Morphine", {"MORPHINE": ["N02AA01"], "DIAMORPHINE": []}, "DIAMORPHINE"),
    ("MYCOFENOLAATMOFETIL", "L04AA06 - Mycophenolic Acid", {"MYCOPHENOLIC ACID": ["L04AA06"]}, None),
    ("MYCOFENOLAAT NATRIUM", "L04AA06 - Mycophenolic Acid", {"MYCOPHENOLIC ACID": ["L04AA06"]}, "MYCOPHENOLIC ACID"),
    ("ALMOTRIPTANMALEAAT", "N02CC05 - Almotriptan", {"ALMOTRIPTAN": ["N02CC05"], "ALMOTRIPTAN MALATE": []},
     "ALMOTRIPTAN"),
    ("ALMOTRIPTANMALAAT", "N02CC05 - Almotriptan", {"ALMOTRIPTAN": ["N02CC05"], "ALMOTRIPTAN MALATE": []},
     "ALMOTRIPTAN MALATE"),
    ("SUNITINIBMALEAAT", "L01EX01 - Sunitinib", {"SUNITINIB MALATE": ["L01EX01"]}, None),
    # Each salt of the row is one of the product.
    ("HYDROCORTISONNATRIUMSUCCINAAT", "H02AB09 - Hydrocortisone", {"HYDROCORTISONE SODIUM PHOSPHATE": ["H02AB09"]},
     None),
    ("PREDNISOLONNATRIUMSUCCINAAT", "H02AB06 - Prednisolone", {"PREDNISOLONE SODIUM PHOSPHATE": ["H02AB06"]}, None),
    ("PREDNISOLONNATRIUMFOSFAAT", "H02AB06 - Prednisolone", {"PREDNISOLONE SODIUM PHOSPHATE": ["H02AB06"]},
     "PREDNISOLONE SODIUM PHOSPHATE"),
    # Some lines of a combination product have one of its substances only.
    ("MOMETASONFUROAAT", "R03AK14 - Indacaterol and mometasone", {"MOMETASONE FUROATE": ["R03AK14"]}, None),
    # A salt in the ATC name, or in the name of the row, is that of the product.
    ("HISTAMINEDIHYDROCHLORIDE", "V04CG03 - Histamine Phosphate", {"HISTAMINE PHOSPHATE": ["V04CG03"]}, None),
    ("PROTAMINEHYDROCHLORIDE", "V03AB14 - Protamine", {"PROTAMINE SULFATE": ["V03AB14"]}, None),
    ("LEVOTHYROXINENATRIUM X-WATER", "H03AA01 - Levothyroxine Sodium", {"LEVOTHYROXINE SODIUM": ["H03AA01"]},
     "LEVOTHYROXINE SODIUM"),
    ("CALCIUMFOLINAAT 5-WATER", "V03AF03 - Calcium Folinate", {"LEUCOVORIN CALCIUM": ["V03AF03"]}, None),
    ("CALCIUMFOLINAAT 5-WATER", "V03AF03 - Calcium Folinate", {"CALCIUM FOLINATE": ["V03AF03"]}, "CALCIUM FOLINATE"),
    ("KALIUMCHLORIDE (E 508)", "A12BA01 - Potassium Chloride", {"POTASSIUM CHLORIDE": ["A12BA01"]},
     "POTASSIUM CHLORIDE"),
    # Two rows fit, or the row with the name does not have the code.
    ("PREDNISOLONPIVALAAT", "H02AB06 - Prednisolone#S01BA04 - Prednisolone Pivalate",
     {"PREDNISOLONE": ["H02AB06"], "PREDNISOLONE PIVALATE, DRIED": ["S01BA04"]}, "PREDNISOLONE"),
    ("TEPOTINIBHYDROCHLORIDE 1-WATER", "L01EP02 - Tepotinib", {"TEPOTINIB": ["L01EX21"]}, None),
    # The substance has a row, so the code does not count.
    ("AMISULPRIDE", "N05AL01 - Sulpiride", {"AMISULPRIDE": ["N05AL05"], "SULPIRIDE": ["N05AL01"]}, "AMISULPRIDE"),
    ("X", "", {"AAA": []}, None),
])
def test_dutch_product_joins_by_its_atc_code(build, substance, atc, molecules, joined):
    rows = build(chembl_drugs=[chembl(n, i, atc_classifications=c) for i, (n, c) in enumerate(molecules.items())],
                 cbg_drugs=[{"registratienummer": "7", "productnaam": "B", "atc": atc, "werkzamestoffen": substance}])
    assert {n: r["country_ids"] for n, r in rows.items()} == {n: {"NL": ["7"]} if n == joined else {} for n in rows}


def test_dutch_product_of_one_substance_joins_no_combination(build):
    atc = "S02CA04 - Triamcinolone And Antiinfectives#D07AB09 - Triamcinolone"
    rows = build(chembl_drugs=[chembl("TRIAMCINOLONE", atc_classifications=["D07AB09"])],
                 who_atc=[{"atc_code": "S02CA04", "name": "triamcinolone and antiinfectives"}],
                 cbg_drugs=[{"registratienummer": "7", "productnaam": "B", "atc": atc,
                             "werkzamestoffen": "TRIAMCINOLONACETONIDE"}])
    assert (rows["TRIAMCINOLONE"]["country_ids"], rows["triamcinolone and antiinfectives"]["country_ids"]) == (
        {"NL": ["7"]}, {})


#: A substance and the ATC name of a relative. The live list has few of these pairs, but a wrong code would give them.
@pytest.mark.parametrize("substance, name", [
    ("INTERFERON BETA-1B", "Interferon beta-1a"), ("INTERFERON BETA-1A", "Interferon beta-1b"),
    ("INTERFERON ALFA-2B", "Interferon alfa-2a"), ("PEGINTERFERON ALFA-2A", "Interferon alfa-2a"),
    ("VITAMINE B12", "Vitamin B1"), ("FACTOR VIII", "Factor VII"), ("FACTOR VIIA", "Factor VII"),
    ("TRASTUZUMAB EMTANSINE", "Trastuzumab"), ("TRASTUZUMAB DERUXTECAN", "Trastuzumab"),
    ("INSULINE GLARGINE", "Insulin"), ("INSULINE ISOFAAN, HUMAAN", "Insulin (Human)"),
    ("KALIUMFLUORIDE", "Sodium Fluoride"), ("KALIUMCHLORIDE", "Sodium Chloride"),
    ("MAGNESIUMCITRAAT", "Potassium Citrate"), ("BEVACIZUMAB BETA", "Bevacizumab"),
    ("EPOETINE ALFA", "Epoetin beta"), ("CEFALEXINE", "Cefaloridine"), ("PREDNISOLON", "Prednisone"),
    ("PREDNISON", "Prednisolone"), ("METHYLPREDNISOLON", "Prednisolone"), ("ESTRIOL", "Estradiol"),
    ("ETHINYLESTRADIOL", "Estradiol"), ("HYDROCHLOORTHIAZIDE", "Chlorothiazide"), ("THIAMFENICOL", "Thiamine"),
    ("LEVOCETIRIZINE", "Cetirizine"), ("ESOMEPRAZOL", "Omeprazole"), ("DEXIBUPROFEN", "Ibuprofen"),
    ("TENOFOVIRALAFENAMIDE", "Tenofovir disoproxil"), ("DIHYDROCODEINE", "Codeine"),
    ("ETOFYLLINE", "Theophylline"), ("THEOFYLLINE", "Etofylline"), ("CYSTAMINE", "Cysteamine"),
    ("CYSTEINE", "Cystine"), ("COLCHICEINE", "Colchicine"), ("ZORUBICINE", "Esorubicin"), ("VITAMINE E", "Vitamin"),
    ("CALCIUMLEVOFOLINAAT", "Calcium folinate"), ("HYDROXYCHLOROQUINE", "Chloroquine"),
])
def test_dutch_product_does_not_join_a_relative_by_a_wrong_code(build, substance, name):
    row = build(chembl_drugs=[chembl(name, atc_classifications=["N02BE01"])], cbg_drugs=[
        {"registratienummer": "7", "productnaam": "B", "atc": f"N02BE01 - {name}", "werkzamestoffen": substance}])[name]
    assert row["country_ids"] == {}


@pytest.mark.parametrize("substance, name", [
    ("INTERFERON BETA-1A", "Interferon beta-1a"), ("VITAMINE B12", "Vitamin B12"), ("FACTOR VIII", "Factor VIII"),
    ("ESTRADIOLVALERAAT", "Estradiol"), ("CABOZANTINIB (S)-MALAAT", "Cabozantinib"),
    ("TAPENTADOL 0,5-FOSFAAT", "Tapentadol"), ("PEMETREXEDDINATRIUM", "Pemetrexed"),
    ("CINACALCETHYDROCHLORIDE", "Cinacalcet"), ("MIDAZOLAMMALEAAT", "Midazolam"), ("KALIUMJODIDE", "Potassium Iodide"),
    ("RIVASTIGMINEWATERSTOFTARTRAAT", "Rivastigmine"), ("TRANEXAMINEZUUR", "Tranexamic acid"),
    ("THEOFYLLINE", "Theophylline"), ("ACETYLCYSTEÏNE", "Acetylcysteine"), ("AMLODIPINEBESILAAT", "Amlodipine"),
    ("COLECALCIFEROL", "Cholecalciferol"), ("METHYLFENIDAATHYDROCHLORIDE", "Methylphenidate"),
    ("PROPYLEENGLYCOL", "Propylene glycol"), ("CHLOORHEXIDINEDIGLUCONAAT", "Chlorhexidine"),
    ("FOLIUMZUUR", "Folic acid"), ("ISOSORBIDEDINITRAAT", "Isosorbide Dinitrate"), ("MACROGOL 4000", "Macrogol"),
])
def test_dutch_spelling_and_salts(build, substance, name):
    row = build(chembl_drugs=[chembl(name, atc_classifications=["N02BE01"])], cbg_drugs=[
        {"registratienummer": "7", "productnaam": "B", "atc": f"N02BE01 - {name}", "werkzamestoffen": substance}])[name]
    assert row["country_ids"] == {"NL": ["7"]}


def test_harvestkit_sees_that_a_build_is_partial(build, tmp_path):
    build(chembl_drugs=[chembl("AAA")])
    out = tmp_path / "out"
    assert "who_atc: not started" in why_partial("unified_drugs", out)
    old, new = (out / f"unified_drugs{sep}manifest.json" for sep in "._")
    assert old.read_text() == new.read_text()


def test_a_build_without_the_files_of_other_packages_is_complete(build, tmp_path, capsys):
    build(**whole(tmp_path, chembl_drugs=[chembl("AAA")]))
    manifest = json.loads((tmp_path / "out" / "unified_drugs_manifest.json").read_text())
    assert (manifest["complete"], manifest["state"]) == (True, "complete")
    assert manifest["missing_optional_sources"] == list(OPTIONAL)
    assert why_partial("unified_drugs", tmp_path / "out") == ""
    out = capsys.readouterr().out
    assert all(name in out for name in OPTIONAL)


def test_a_damaged_file_of_another_package_still_counts(build, tmp_path):
    build(tripsit_drugs='{"name": "AAA"}\n{"na')
    assert "tripsit_drugs: damaged" in why_partial("unified_drugs", tmp_path / "out")


def checkpoint(folder, name, cursor=None, **fields):
    folder.mkdir(exist_ok=True)
    (folder / f"{name}_checkpoint.json").write_text(json.dumps({"cursor": cursor, "size": 0, **fields}))


HARVESTED = [n for n in unified.SOURCES if n not in OPTIONAL]


def whole(tmp_path, **rows):
    """The harvests of this package, each at its end. Returns the arguments of the build."""
    harvests = {n: rows.get(n, []) for n in HARVESTED}
    for name, lines in harvests.items():
        checkpoint(tmp_path / "in", name, size=sum(len(json.dumps(r)) + 1 for r in lines))
    return harvests


def manifest_of(tmp_path):
    return json.loads((tmp_path / "out" / "unified_drugs_manifest.json").read_text())


def test_a_folder_with_each_checkpoint_at_its_end_is_complete(build, tmp_path):
    build(**whole(tmp_path, chembl_drugs=[chembl("AAA")]))
    assert manifest_of(tmp_path)["complete"] is True


def test_empty_files_without_a_checkpoint_are_not_complete(build, tmp_path):
    build(**{n: [] for n in HARVESTED})
    manifest = manifest_of(tmp_path)
    assert manifest["complete"] is False
    assert manifest["incomplete_sources"] == {n: "no_checkpoint" for n in HARVESTED}
    assert manifest["sources"]["who_atc"] == {"state": "partial", "reason": "no checkpoint"}
    assert "who_atc: no checkpoint" in why_partial("unified_drugs", tmp_path / "out")


def test_one_harvest_without_its_checkpoint_is_not_complete(build, tmp_path):
    harvests = whole(tmp_path)
    (tmp_path / "in" / "who_atc_checkpoint.json").unlink()
    build(**harvests)
    assert manifest_of(tmp_path)["incomplete_sources"] == {"who_atc": "no_checkpoint"}


@pytest.mark.parametrize("left", [0, 1])
def test_a_file_that_lacks_recorded_rows_is_not_complete(build, tmp_path, left):
    rows = [chembl("AAA", 1), chembl("BBB", 2)]
    harvests = whole(tmp_path, chembl_drugs=rows)
    build(**{**harvests, "chembl_drugs": rows[:left]})
    assert manifest_of(tmp_path)["incomplete_sources"] == {"chembl_drugs": "cut"}


@pytest.mark.parametrize("loss", [{"failed": {"count": 1, "ids": ["1"]}}, {"lost": 2}, {"cut": ["a"]}])
@pytest.mark.parametrize("name", ["who_atc", "tripsit_drugs"])
def test_a_harvest_with_a_loss_is_not_complete(build, tmp_path, loss, name):
    harvests = whole(tmp_path)
    checkpoint(tmp_path / "in", name, **loss)
    build(**{**harvests, name: []})
    assert manifest_of(tmp_path)["incomplete_sources"] == {name: "cut"}


def test_a_file_of_another_package_needs_no_checkpoint(build, tmp_path):
    build(**whole(tmp_path), tripsit_drugs=[])
    assert manifest_of(tmp_path)["complete"] is True


def test_a_cut_labels_file_gives_unknown_and_never_no_warning(build, tmp_path):
    labels = [{**x, **PLAIN} for x in REAL_LABELS]
    harvests = whole(tmp_path, chembl_drugs=REAL_CHEMBL, openfda_labels=labels)
    name = REAL_CHEMBL[0]["pref_name"]
    assert build(**harvests)[name]["black_box_warning"] is False
    assert build(**{**harvests, "openfda_labels": labels[:1]})[name]["black_box_warning"] is None


@pytest.mark.parametrize("kill", [1, 2, 3, 4, 5])
def test_a_killed_build_leaves_no_complete_manifest_beside_new_rows(build, tmp_path, monkeypatch, kill):
    harvests = whole(tmp_path, chembl_drugs=[chembl("AAA")])
    build(**harvests)
    out = tmp_path / "out"
    old = (out / "unified_drugs.jsonl").read_text()
    replace, calls = unified.os.replace, []

    def killed(*args):
        calls.append(args)
        if len(calls) == kill:
            raise KeyboardInterrupt
        replace(*args)

    monkeypatch.setattr(unified.os, "replace", killed)
    with pytest.raises(KeyboardInterrupt):
        build(**{**harvests, "chembl_drugs": []})
    if (out / "unified_drugs.jsonl").read_text() != old:
        for name in ("unified_drugs_manifest.json", "unified_drugs.manifest.json"):
            manifest = json.loads((out / name).read_text())
            assert manifest["complete"] is False, name
        assert why_partial("unified_drugs", out)


TWO_ROWS = {"who_atc": {"atc_code": "N02BA01", "name": "aspirin"}, "openfda_labels": label("AAA", **PLAIN)}


@pytest.mark.parametrize("left", [0, 1], ids=["emptied", "cut"])
@pytest.mark.parametrize("name", sorted(TWO_ROWS))
def test_a_checkpoint_without_a_size_does_not_say_that_the_file_is_whole(build, tmp_path, name, left):
    labels = [label("AAA", number=n, **PLAIN) for n in ("L1", "L2")]
    harvests = whole(tmp_path, chembl_drugs=[chembl("AAA")], openfda_labels=labels)
    (tmp_path / "in" / f"{name}_checkpoint.json").write_text('{"cursor": null, "total": 2}')
    row = build(**{**harvests, name: [TWO_ROWS[name]][:left]})["AAA"]
    manifest = manifest_of(tmp_path)
    assert manifest["incomplete_sources"] == row["incomplete_sources"] == {name: "old_checkpoint"}
    assert manifest["sources"][name] == {"state": "partial", "reason": "old checkpoint"}
    assert row["black_box_warning"] is (None if name == "openfda_labels" else False)


@pytest.mark.parametrize("name", ["who_atc", "openfda_labels", "tripsit_drugs"])
def test_the_checkpoint_of_another_dataset_does_not_count(build, tmp_path, name):
    harvests = whole(tmp_path, chembl_drugs=[chembl("AAA")], openfda_labels=[label("AAA", **PLAIN)])
    checkpoint(tmp_path / "in", name, dataset="other", size=0)
    row = build(**{name: [], **harvests})["AAA"]
    assert manifest_of(tmp_path)["incomplete_sources"] == {name: "no_checkpoint"}
    assert row["black_box_warning"] is (None if name == "openfda_labels" else False)


@pytest.mark.parametrize("fields, reason", [
    ({"failed": {"count": 1, "ids": ["1"]}, "lost": 1}, "failed items"),
    ({"lost": 2}, "lost rows"), ({"cut": ["a"]}, "lost rows"),
    ({"cursor": 3, "lost": 2}, "stopped")])
def test_the_manifest_names_a_loss_in_the_words_of_harvestkit(build, tmp_path, fields, reason):
    harvests = whole(tmp_path)
    checkpoint(tmp_path / "in", "who_atc", dataset="who_atc", **fields)
    build(**harvests)
    manifest = manifest_of(tmp_path)
    assert manifest["sources"]["who_atc"] == {"state": "partial", "reason": reason}
    assert manifest["incomplete_sources"] == {"who_atc": "cut"}


def test_a_resumed_harvest_of_an_old_harvestkit_is_not_whole(build, tmp_path, monkeypatch, capsys):
    """harvestkit up to 0.1.3a1 saved a cursor and a total. Its part number points at
    another month today, so the resumed harvest skips labels and still ends."""
    def record(number, substance, boxed=""):
        fields = ("brand_name", "generic_name", "manufacturer_name", "product_type", "route", "substance_name",
                  "unii", "application_number", "rxcui", "package_ndc", "spl_id")
        openfda = {**{f: ["x"] for f in fields}, "substance_name": [substance], "generic_name": [substance]}
        sections = ("indications_and_usage", "warnings", "dosage_and_administration", "drug_interactions",
                    "adverse_reactions", "description", "active_ingredient", "inactive_ingredient",
                    "spl_product_data_elements")
        return {"set_id": number, "id": number, "effective_time": "20200101", "openfda": openfda,
                "boxed_warning": [boxed] if boxed else None, **{f: ["x"] for f in sections}}

    source = all_sources()["openfda_labels"]
    months = {"old": [record("A", "AAA"), record("B", "BBB")],
              "skipped": [record("W", "FLUOROURACIL", "WARNING")],
              "resumed": [record("F", "FLUOROURACIL"), record("C", "CCC", "WARNING")]}
    monkeypatch.setattr(source, "partitions", lambda self: [{"search": name} for name in months])

    def get_json(self, url, params=None):
        found = months[params["search"]][params["skip"]:]
        return {"meta": {"results": {"total": len(found)}}, "results": found}

    monkeypatch.setattr(source, "get_json", get_json)
    harvests = whole(tmp_path, chembl_drugs=REAL_CHEMBL)
    del harvests["openfda_labels"]
    folder = tmp_path / "in"
    old = [source().map_row(r) for r in months["old"]]
    (folder / "openfda_labels.jsonl").write_text("".join(json.dumps(r) + "\n" for r in old))
    (folder / "openfda_labels_checkpoint.json").write_text('{"cursor": {"part": 2, "skip": 0}, "total": 2}')

    assert source(delay=0).run(folder) == 4
    left = json.loads((folder / "openfda_labels_checkpoint.json").read_text())
    assert (left["cursor"], left["added"], left["total"]) == (None, 2, 4)
    capsys.readouterr()
    row = build(**harvests)["FLUOROURACIL"]
    assert row["black_box_warning"] is None
    assert row["incomplete_sources"] == {"openfda_labels": "old_checkpoint"}
    assert manifest_of(tmp_path)["complete"] is False
    assert "openfda_labels: " in (err := capsys.readouterr().err) and "--refresh" in err


def test_the_log_of_an_old_checkpoint_names_each_cause(build, tmp_path, capsys):
    harvests = whole(tmp_path, chembl_drugs=[chembl("AAA")])
    (tmp_path / "in" / "who_atc_checkpoint.json").write_text('{"cursor": null, "total": 2}')
    build(**{**harvests, "who_atc": [TWO_ROWS["who_atc"]]})
    assert ("  [WARN] who_atc: the checkpoint does not record every row, so rows may be missing "
            "(harvestkit 0.1.5a1 or older, a killed run, or a checkpoint that was moved away "
            "or damaged); harvest it again with --refresh\n"
            ) in capsys.readouterr().err
