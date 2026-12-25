# Unified dataset
<!-- agent-hint
covers: join, fields, combinations, boxed warnings, manifest, publication
source: pysubstance/unified.py
generated: no
verify: python ../.github/scripts/check_examples.py
see: sources.md
-->

`pysubstance.unified` reads harvest files and writes `unified_drugs.jsonl`, with one row for each substance name.

```bash
python -m pysubstance.unified --input data --output data
```

`--input` names the folder of the harvest files. The default is `~/.cache/metadatarr/scrapers/`, also when `--output` names another folder. `pysubstance.unified.build(input, output)` does the same from Python, and needs an output folder that exists.

## Inputs

A row comes from ChEMBL, RxNorm (`IN` and `PIN`), the fifth level of the WHO ATC index, EMA, TripSit or Erowid. Each other source adds to a row that exists, or adds nothing.

The build reads 20 harvests of this package, marked in [Sources](sources.md). It also reads four files that this package does not harvest: `tripsit_drugs.jsonl`, `erowid_substances.jsonl`, `wiktionary_pronunciations.jsonl` and `cmu_pronunciations.jsonl`. An absent file of these four does not make the build incomplete: the log names it, and the manifest lists it in `missing_optional_sources`.

A harvest that is not known to be whole is used as it is, with a warning.

## Example

This example builds from three invented harvest files. It shows that a warning of a label reaches the row. The `redirect_stdout` call hides the progress lines of the build.

```python
import contextlib
import io
import json
from pathlib import Path

from pysubstance.unified import build

data = Path("data")
data.mkdir()


def write(name, *rows):
    (data / f"{name}.jsonl").write_text("".join(json.dumps(row) + "\n" for row in rows))


write("chembl_drugs", {"pref_name": "EXAMPLINIB", "chembl_id": "CHEMBL0",
                       "synonyms": [{"name": "Exa"}]})
write("fda_ndc", {"substance_name": "EXAMPLINIB", "brand_name": "Exabrand", "product_ndc": "0000-0001",
                  "active_numerator_strength": "5", "active_ingred_unit": "mg/1"})
write("openfda_labels", {"set_id": "label-1", "substance_name": ["EXAMPLINIB"],
                         "boxed_warning": "Invented warning."})
with contextlib.redirect_stdout(io.StringIO()):
    build(data, data)


def find(name, path="data/unified_drugs.jsonl"):
    with open(path, encoding="utf-8") as rows:
        for row in map(json.loads, rows):
            if name.lower() in (n.lower() for n in [row["inn"], *row["synonyms"]]):
                yield row


row = next(find("exa"))
print(row["inn"], row["black_box_warning"], row["withdrawn"])
print(row["brand_names"], row["country_ids"])
manifest = json.loads((data / "unified_drugs.manifest.json").read_text())
print(manifest["rows"], manifest["complete"], manifest["incomplete_sources"]["rxnorm_drugs"])
```

```text
EXAMPLINIB True None
['Exabrand'] {'US': ['0000-0001']}
1 False absent
```

### Find a substance

A name can be a synonym of its row: vitamin D3 stands in the row CHOLECALCIFEROL, and acetylsalicylic acid in the row ASPIRIN. Search `inn` and `synonyms`, as `find` does.

## Fields

| Field | Type | Description |
| --- | --- | --- |
| `inn` | string | Preferred or canonical substance name. |
| `chembl_id` | string or null | ChEMBL molecule identifier. |
| `rxcui` | string or null | RxNorm concept unique identifier. |
| `kegg_id` | string or null | KEGG DRUG identifier. |
| `pubchem_cid` | integer or null | PubChem compound identifier. |
| `atc_codes` | list of strings | WHO ATC codes. EMA can give an ATCvet code. |
| `atc_hierarchy` | object or null | Level 1-4 ATC hierarchy names and codes. |
| `max_phase` | as ChEMBL gives it, or null | ChEMBL clinical development phase. |
| `molecule_type` | string or null | ChEMBL molecule type. |
| `first_approval` | integer or null | First approval year when known. |
| `withdrawn` | true or null | True when ChEMBL marks the drug as withdrawn in at least one country. **Null means unknown, not "still on the market".** No source states that a drug is not withdrawn, so the value is never false. |
| `black_box_warning` | boolean or null | Whether the drug has a boxed warning, from ChEMBL and the openFDA labels. **False means that no label that names the drug has a warning. It does not prove that the drug has none.** **Null means unknown, not "no warning".** See [Boxed warnings](#boxed-warnings). |
| `chembl_flags` | object or null | `withdrawn_flag` and `black_box_warning` as ChEMBL gives them. ChEMBL documents 0 as the default value of both, so 0 does not say that there is no warning. |
| `usan_stem` | string or null | USAN stem when available. |
| `molecular_formula` | string or null | Molecular formula from KEGG. |
| `smiles` | string or null | Canonical SMILES. |
| `inchi` | string or null | Standard InChI. |
| `synonyms` | list of strings | Synonyms from ChEMBL. See [Find a substance](#find-a-substance). |
| `brand_names` | list of strings | Brand names from national registries and FDA sources. |
| `country_ids` | object | Mapping from country code to lists of local registration identifiers. |
| `country_status` | object | Country code, then registration identifier, then the list of statuses that the registry gives. |
| `combinations` | list of objects | Products and labels that have this substance and others: `source`, `country`, `brand`, `id`, `status`, `substances`, and `boxed_warning` when the label has one. |
| `ipa` | object | Language code to IPA pronunciation, from `wiktionary_pronunciations`. |
| `arpabet` | string or null | ARPABET pronunciation, from `cmu_pronunciations`. |
| `synonym_pronunciations` | object | Pronunciations of synonyms of the row: the word in lower case, then its `ipa` and `arpabet`. `ipa` and `arpabet` of the row are only for `inn`. |
| `categories` | list of strings | Categories from `tripsit_drugs` and `erowid_substances`. |
| `tripsit_summary` | string or null | Summary from TripSit, or else the Erowid description. |
| `conflicts` | object | Field name to the list of values that the sources do not agree on. Each item has `source` and `value`. When two ChEMBL molecules have one name, the last one fills the row. A record with the name of the row wins over one that came through a synonym. |
| `incomplete_sources` | object | Source name to `cut` (the harvest did not reach its end, has failed items or lost rows, or the file has fewer bytes than its checkpoint records), `no_checkpoint` (no checkpoint of this dataset beside the file, so it may hold only a part), `old_checkpoint` (the checkpoint records no size, or fewer added rows than its total, so the file is not known to be whole), `absent` (no file) or `damaged` (a line was skipped, or had bytes that are not UTF-8). An absent file of `tripsit_drugs`, `erowid_substances`, `wiktionary_pronunciations` or `cmu_pronunciations` is not named: this package does not harvest them. Empty when the build had every other source. |

## Combinations and names

A combination product gives no brand name, identifier or warning to its single substances. It stands in their `combinations`, and in a row of its own when a source has one for the combination, for example EMA.

A Dutch product (`cbg_drugs`) joins on its substance name first, then on the same name in one spelling for Dutch and English. Only a spelling that one row has counts. So AMLODIPINEBESILAAT joins amlodipine besylate when that row exists.

Other products join on the ATC field, which has a code and an English name. The row must have both, and the English name must be that of the Dutch substance. So an epoetin with `B03XA01 - Erythropoietin` does not join EPOETIN BETA.

The salt rule of this step: a salt without a row of its own joins its parent substance, a salt in the ATC name must also stand in the Dutch name, and a product never joins the row of another salt. So a product of hydrocortisone sodium succinate does not join HYDROCORTISONE SODIUM PHOSPHATE. MYCOFENOLAATMOFETIL is not a salt of mycophenolic acid, so it does not join that row. A product that fails one of these checks joins no row.

A Swiss product (`swissmedic_drugs`) has an ATC code and the Latin names of its substances. It joins the row that has the code and the name of the substance, with or without its salt. A salt with a row of its own joins that row when its parent has the code. The list also has old codes that no row has. A product with one of these joins the row with its name, when that row has no code, or a code of the same main group (the first three characters).

When the code stands only at another substance, the product joins no row, because the name or the code is wrong. For example, some lisdexamfetamine products are in the list as dexamfetamine. This also refuses right names whose code stands at the row of a group or of a salt, for example epoetin alfa at EPOETIN BETA. The salt rule is the same as for the Dutch list. A product of two or more substances joins only the row of the combination with its code. A product without a substance joins no row. A file without the fields `atc_code` and `wirkstoffe` joins no product.

A Japanese product (`pmda_drugs`) gives a brand name only, without an id.

## Boxed warnings

- `true`: ChEMBL reports a warning, or a label of the substance, or of one of its salts or forms, has one.
- `false`: `openfda_labels` is not in `incomplete_sources`, at least one label of the substance was found, no label with a boxed warning names the substance (a label of a combination included, and a label that has it in its list of ingredients, also as a salt or metal of one word), and ChEMBL reports none for the substance or another form of it. The value can be `false` also when `chembl_drugs` is in `incomplete_sources`. ChEMBL was then not read, or not fully.
- `null`: unknown. `openfda_labels` is in `incomplete_sources`, or no label of the substance was found, or a label with a warning can be of this substance but the join is not certain, for example because two substances share the name or because the label gives only a list of ingredients, or ChEMBL reports a warning for another form of the substance. In the last two cases `conflicts` has the warning: the `name` on the label and its `labels` (openFDA `set_id`), or the `name` of the other form. A name from a list of ingredients has at most 10 `labels`. The value is also `null` when the substance is in a combination whose label has a warning. That warning stands in `combinations`, not in `conflicts`.

Never show `null` as "no warning". Many openFDA labels with a boxed warning have no substance name, generic name or UNII: 61% of them in one full harvest. Almost all of these have `spl_product_data_elements`, a text with the brand name and all ingredients. The text does not say which ingredient is active, so a label of this kind never gives `true`, and an inactive ingredient, for example mannitol, is `null` too. A salt or a metal of one word, for example calcium or tromethamine, is also a part of other names. When the word stands in such a text, the row is `null`, but `conflicts` does not show the label.

A label without a name field and without `spl_product_data_elements` changes no row. The manifest counts it in `boxed_warning_labels_without_a_name`.

When no label in the file has the field `spl_product_data_elements`, `false` speaks only for the labels that have a name, and most labels with a boxed warning have none. Then harvest `openfda_labels` with `--refresh`, and build again.

The build cannot tell an active ingredient from an excipient in this text. [Issue 21](https://github.com/LeMetadatarr/pysubstance/issues/21) records this limit.

A label is joined on `substance_name` and UNII first, then on `generic_name` without the words of salts and dosage forms. When `openfda_labels` is in `incomplete_sources`, for example because it has no checkpoint or has a damaged line, no value is `false`.

A `--refresh` of a labels folder that harvestkit 0.1.5a1 or older wrote keeps the labels that the FDA has removed since then. The build reads them as it reads the other labels. So a value can rest on a label that the FDA has removed.

## Manifest

The build writes `unified_drugs_manifest.json` beside the dataset, and the same content as `unified_drugs.manifest.json`, the name of earlier versions. Before the build replaces the dataset, it writes both as partial, with the source `unified_drugs` and the reason `stopped`, so a build that was stopped is not complete. They have the number of `rows`, `complete`, `incomplete_sources`, `missing_optional_sources`, `damaged_lines` (for each source, how many lines were skipped and how many had bytes that are not UTF-8), and two counts of labels with a boxed warning that no row shows: `boxed_warning_labels_without_a_name` and `boxed_warning_labels_of_no_row`. They also have `state` and `sources`, in the form that `harvestkit.publish` reads.

`complete` is true when `incomplete_sources` is empty. For each of the 20 harvests of this package, the file is then there, no line of it is damaged, and its checkpoint:

- is of that dataset and is at its end,
- records no failed item, lost row or cut part,
- records a size, and the file has at least that many bytes,
- records all its rows as added.

A file of the four other sources can have no checkpoint, and the build then names no fault for it.

In a harvest of this package, three things leave a checkpoint that records fewer added rows than the file has: harvestkit 0.1.5a1 or older, which records no added rows; a `grls_drugs` run that continues after a kill (see [harvest.md](harvest.md)); and a run of a harvester with a row ID without a checkpoint, or with a damaged one, because it adds only the rows that the file does not have. The build names such a harvest `old_checkpoint`. Harvest it again with `--refresh`. A killed run of another harvester is `cut`, and a plain run finishes it. A harvester without a row ID, without a checkpoint or with a damaged one, sets the old file aside and collects it whole on a plain run. `complete` does not tell how old the data is, and it does not say that a value is known.

## Publish

harvestkit can push a file to a Hugging Face dataset. It needs the extra `hf`, and it chooses no licence: the licence depends on the terms of each source.

```bash
python -m harvestkit.publish --name unified_drugs --output data --collection drugs-and-substances --dry-run
```

A dry run uploads nothing. `harvestkit.publish` reads `unified_drugs_manifest.json`. It pushes a partial build with a warning that names each source and its reason, and the dataset card says that the data is partial. With `--require-complete` it refuses a partial build before any upload. A folder that pysubstance 0.1.11a1 or older built has no such manifest, so `harvestkit.publish` warns that its state is unknown, the dataset card says so, and `--require-complete` refuses it. Build it again before you publish it. See the [publish page of harvestkit](https://github.com/LeMetadatarr/harvestkit/blob/dev/docs/publish.md).

---
[← Prev](sources.md) · [Home](index.md)
