"""A refresh that lacks drugs of the old file keeps it: the CSV file can be cut short."""
import json

from harvestkit import run_cli

from pysubstance.harvest.drugbank_open import COLUMNS, DrugbankOpenSource


def harvest(csv, folder, ids, *args):
    lines = [",".join(COLUMNS.values())]
    lines += [",".join([n] + ["x"] * (len(COLUMNS) - 1)) for n in ids]
    csv.write_text("\n".join(lines) + "\n")
    run_cli(DrugbankOpenSource,
            ["--output", str(folder), "--delay", "0", "--csv", str(csv), *args])


def rows(folder, suffix=""):
    path = folder / f"drugbank_open.jsonl{suffix}"
    return [json.loads(line)["drugbank_id"] for line in path.read_text().splitlines()]


def test_the_same_path_with_fewer_drugs_keeps_the_old_file(tmp_path):
    out = tmp_path / "out"
    harvest(tmp_path / "a.csv", out, ("DB1", "DB2", "DB3"))
    harvest(tmp_path / "a.csv", out, ("DB1",), "--refresh")  # as a file cut short

    assert rows(out) == ["DB1"]
    assert rows(out, ".kept-1") == ["DB1", "DB2", "DB3"]


def test_another_file_keeps_the_old_file(tmp_path):
    out = tmp_path / "out"
    harvest(tmp_path / "a.csv", out, ("DB1", "DB2", "DB3"))
    harvest(tmp_path / "b.csv", out, ("DB1",), "--refresh")

    assert rows(out, ".kept-1") == ["DB1", "DB2", "DB3"]
