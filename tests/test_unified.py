"""The unified build: unknown values, conflicts, the input folder. All rows are invented."""
import json

import pytest

from pysubstance import unified


@pytest.fixture
def build(tmp_path):
    def run(*options, **harvests):
        source, out = tmp_path / "in", tmp_path / "out"
        source.mkdir(exist_ok=True)
        for name, rows in harvests.items():
            text = rows if isinstance(rows, str) else "".join(json.dumps(r) + "\n" for r in rows)
            (source / f"{name}.jsonl").write_text(text)
        unified.main(["--input", str(source), "--output", str(out), *options])
        lines = (out / "unified_drugs.jsonl").read_text().splitlines()
        return {r["inn"]: r for r in map(json.loads, lines)}
    return run


def chembl(name, number=1, **fields):
    return {"chembl_id": f"CHEMBL{number}", "pref_name": name, "atc_classifications": [], "synonyms": [], **fields}


def syn(name):
    return {"name": name, "syn_type": "OTHER", "language": ""}


@pytest.mark.parametrize("given, expected", [
    ({}, None), ({"withdrawn_flag": None}, None),
    ({"withdrawn_flag": False}, False), ({"withdrawn_flag": True}, True),
])
def test_withdrawn_is_null_when_nobody_tells(build, given, expected):
    assert build(chembl_drugs=[chembl("AAA", **given)])["AAA"]["withdrawn"] is expected


@pytest.mark.parametrize("given, expected", [(None, None), (-1, None), (0, False), (1, True)])
def test_black_box_warning_is_carried(build, given, expected):
    assert build(chembl_drugs=[chembl("AAA", black_box_warning=given)])["AAA"]["black_box_warning"] is expected


def test_substance_that_chembl_does_not_have_is_unknown(build):
    row = build(rxnorm_drugs=[{"rxcui": "1", "name": "bbb", "tty": "IN", "atc_codes": []}])["bbb"]
    assert (row["withdrawn"], row["black_box_warning"]) == (None, None)


def test_boxed_warning_of_a_label_wins_and_the_conflict_stays(build):
    row = build(chembl_drugs=[chembl("AAA", black_box_warning=0)],
                openfda_labels=[{"generic_name": "", "substance_name": ["AAA"], "boxed_warning": "WARNING"}])["AAA"]
    assert row["black_box_warning"] is True
    assert row["conflicts"]["black_box_warning"] == [
        {"source": "chembl_drugs", "value": False}, {"source": "openfda_labels", "value": True}]


def test_label_of_a_combination_warns_about_no_single_substance(build):
    rows = build(chembl_drugs=[chembl("AAA", 1), chembl("BBB", 2)],
                 openfda_labels=[{"generic_name": "", "substance_name": ["AAA", "BBB"], "boxed_warning": "W"}])
    assert [rows[n]["black_box_warning"] for n in ("AAA", "BBB")] == [None, None]


def test_two_molecules_with_one_name_keep_both(build):
    row = build(chembl_drugs=[chembl("AAA", 1, withdrawn_flag=False, inchi=""),
                              chembl("aaa", 2, withdrawn_flag=True, inchi="InChI=2")])["AAA"]
    assert (row["chembl_id"], row["withdrawn"], row["inchi"]) == ("CHEMBL1", True, None)
    assert row["conflicts"]["chembl_id"] == [
        {"source": "chembl_drugs", "value": "CHEMBL1"}, {"source": "chembl_drugs", "value": "CHEMBL2"}]
    assert row["conflicts"]["inchi"] == [{"source": "chembl_drugs", "value": "InChI=2"}]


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
        "rxcui": ["1", "2"], "kegg_id": ["D1", "D2"], "atc_codes": ["B01AA02"]}


def test_status_of_a_registry_is_kept(build):
    row = build(chembl_drugs=[chembl("AAA")],
                ema_epar=[{"inn_common_name": "aaa", "product_number": "EMEA/1", "authorisation_status": "Refused"}],
                fda_orange_book=[{"ingredient": "AAA", "appl_no": "N1", "drug_type": t} for t in ("RX", "DISCN")])["AAA"]
    assert row["country_ids"] == {"EU": ["EMEA/1"], "US": ["N1"]}
    assert row["country_status"] == {"EU": {"EMEA/1": ["Refused"]}, "US": {"N1": ["RX", "DISCN"]}}


def test_row_without_conflict_has_an_empty_object(build):
    row = build(chembl_drugs=[chembl("AAA")])["AAA"]
    assert row["conflicts"] == {} and "_origin" not in row


def test_cut_file_raises_and_the_earlier_output_stays(build, tmp_path):
    build(chembl_drugs=[chembl("AAA")])
    with pytest.raises(ValueError, match="chembl_drugs.jsonl, line 2"):
        build(chembl_drugs=json.dumps(chembl("BBB")) + '\n{"chembl_id": "CH')
    assert [json.loads(x)["inn"] for x in (tmp_path / "out" / "unified_drugs.jsonl").read_text().splitlines()] == ["AAA"]


def test_harvest_that_did_not_end_raises(build, tmp_path):
    (tmp_path / "in").mkdir()
    checkpoint = tmp_path / "in" / "chembl_drugs_checkpoint.json"
    checkpoint.write_text('{"cursor": 100, "total": 1}')
    with pytest.raises(ValueError, match="chembl_drugs"):
        build(chembl_drugs=[chembl("AAA")])
    assert set(build("--allow-partial")) == {"AAA"}
    checkpoint.write_text('{"cursor": null, "total": 1}')
    assert set(build()) == {"AAA"}


def test_folder_without_a_harvest_raises(build):
    with pytest.raises(FileNotFoundError):
        build()


def test_input_is_the_output_folder_by_default(tmp_path):
    (tmp_path / "chembl_drugs.jsonl").write_text(json.dumps(chembl("AAA")) + "\n")
    unified.main(["--output", str(tmp_path)])
    assert json.loads((tmp_path / "unified_drugs.jsonl").read_text())["inn"] == "AAA"
