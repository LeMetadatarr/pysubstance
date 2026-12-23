"""The help of ``pysubstance-harvest``, and repeated rows of GRLS. All pages are invented."""
import json
from types import SimpleNamespace

import pytest
from harvestkit.engine import all_sources

from pysubstance.harvest import grls_drugs, main

FORM = '<input name="__VIEWSTATE" value="x">'
HEADERS = ["Регистрационный номер", "Торговое наименование", "МНН", "Производитель", "Страна",
           "Форма выпуска", "Дозировка"]
ASPIRIN = ["N1", "Аспирин", "кислота", "Байер", "Германия", "таблетки", "500 мг"]
OTHER_DOSE = [*ASPIRIN[:-1], "100 мг"]


@pytest.mark.parametrize("flag", ["--help", "-h"])
def test_help_names_the_scrapers(flag, capsys):
    assert main([flag]) == 0
    out = capsys.readouterr().out
    assert "usage: pysubstance-harvest" in out and all(name in out for name in all_sources())


def test_an_unknown_name_is_still_an_error(capsys):
    assert main(["nothing"]) == 2
    assert "unknown scraper" in capsys.readouterr().err


class Site:
    """A search that gives each drug of a letter."""

    def __init__(self, answers):
        self.answers = answers

    def get(self, url, **kwargs):
        return SimpleNamespace(text=FORM, raise_for_status=lambda: None)

    def post(self, url, data, **kwargs):
        rows = [HEADERS, *self.answers[data["ctl00$plate$txtMNN"]]]
        table = "".join("<tr>" + "".join(f"<td>{c}</td>" for c in row) + "</tr>" for row in rows)
        return SimpleNamespace(text=f"{FORM}<table>{table}</table>", raise_for_status=lambda: None)


def harvest(folder, limit=0):
    source = grls_drugs.GrlsDrugsSource(delay=0)
    source._session = Site({"а": [ASPIRIN, ASPIRIN], "с": [ASPIRIN, OTHER_DOSE]})
    source.run(folder, limit=limit)
    return [json.loads(line) for line in (folder / "grls_drugs.jsonl").read_text().splitlines()]


@pytest.mark.parametrize("limit", [0, 1])
def test_a_drug_of_two_letters_is_one_row_also_after_a_resume(limit, tmp_path, monkeypatch):
    monkeypatch.setattr(grls_drugs, "_QUERIES", ["а", "с"])
    if limit:
        assert len(harvest(tmp_path, limit=limit)) == 1
    rows = harvest(tmp_path)
    assert [(r["dosage"], r["query_letter"]) for r in rows] == [("500 мг", "а"), ("100 мг", "с")]
