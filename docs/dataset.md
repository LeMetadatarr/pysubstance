# Dataset

## What this repo produces

`pysubstance` harvests pharmaceutical and drug-registry data from 26 public sources. The sources include national drug registries (AEMPS, ANSM, ANVISA, CBG, ISP, PHARMAC, ANMAT, Health Canada, Swissmedic, TITCK, GRLS, Codifa, FASS, PMDA), FDA sources (NDC, Orange Book, openFDA labels), WHO classifications (ATC and INN), RxNorm, DailyMed, ChEMBL, KEGG, DrugBank Open Data, PubChem, and EMA EPAR.

Each harvester writes one JSONL file in the output directory. The package also provides `pysubstance.unified`, which reads the raw JSONL files and builds one normalized file named `unified_drugs.jsonl`. The unified file has one row per International Nonproprietary Name (INN) or active ingredient, joined on ChEMBL as the anchor and enriched with identifiers and brand names from the other sources.

## Dataset format

### Raw harvesters

Each raw harvester emits one row per source record. The exact schema depends on the source. Examples include:

- `chembl_drugs`: `chembl_id`, `pref_name`, `max_phase`, `molecule_type`, `first_approval`, `atc_classifications`, `usan_stem`, `withdrawn_flag`, `synonyms`, `pubchem_cid`, `inchi`, `canonical_smiles`.
- `openfda_labels`: `set_id`, `brand_name`, `generic_name`, `manufacturer_name`, `product_type`, `route`, `substance_name`, `ndc`, `rxcui`, `indications_and_usage`, `warnings`, `boxed_warning`, `spl_product_data_elements`.
- `fda_ndc`: `product_ndc`, `generic_name`, `brand_name`, `labeler_name`, `dosage_form`, `route`, `substance_name`, `marketing_start_date`.
- `who_atc`: `atc_code`, `name`, `ddd`, `uom`, `adm_r`, `level1_code`, `level1_name`, `level2_code`, `level2_name`, `level3_code`, `level3_name`, `level4_code`, `level4_name`.
- `pubchem_compounds`: `cid`, `iupac_name`, `molecular_formula`, `molecular_weight`, `canonical_smiles`, `inchi`, `inchikey`, `charge`, `xlogp`, `exact_mass`, `synonyms`.

Inspect the source module or the JSONL file for the full schema of a given harvester.

#### How each source was checked

Each parser runs in the tests against a good answer and against damaged ones. The table says on what real data it also ran.

| Source | Real data |
| --- | --- |
| `aemps_drugs`, `anmat_drugs`, `ansm_drugs`, `anvisa_drugs`, `cbg_drugs`, `chembl_drugs`, `dailymed_names`, `ema_epar`, `fass_drugs`, `fda_ndc`, `fda_orange_book`, `isp_drugs`, `openfda_labels`, `pharmac_drugs`, `pmda_drugs`, `swissmedic_drugs`, `titck_drugs` | Live answers of the site. |
| `pubchem_compounds`, `rxnorm_drugs`, `who_atc` | Live answers for the first page or the first group only. |
| `health_canada_drugs` | The whole extract in the Wayback Machine copy of 2026-12-17: 13,400 products. The site itself did not answer. |
| `drugbank_open`, `grls_drugs`, `kegg_drugs`, `who_inn` | None. These parsers ran on invented data only, so check the rows before you use them. |
| `codifa_drugs` | Gives no rows: the site lists no drugs in its pages, and the harvest stops with an error. |

### `unified_drugs.jsonl`

One row per INN or active ingredient. Each row is a JSON object with these fields:

| Field | Type | Description |
| --- | --- | --- |
| `inn` | string | Preferred or canonical substance name. |
| `chembl_id` | string or null | ChEMBL molecule identifier. |
| `rxcui` | string or null | RxNorm concept unique identifier. |
| `kegg_id` | string or null | KEGG DRUG identifier. |
| `pubchem_cid` | integer or null | PubChem compound identifier. |
| `atc_codes` | list of strings | WHO ATC codes. |
| `atc_hierarchy` | object or null | Level 1-4 ATC hierarchy names and codes. |
| `max_phase` | integer or null | ChEMBL clinical development phase. |
| `molecule_type` | string or null | ChEMBL molecule type. |
| `first_approval` | integer or null | First approval year when known. |
| `withdrawn` | true or null | True when ChEMBL marks the drug as withdrawn in at least one country. **Null means unknown, not "still on the market".** No source states that a drug is not withdrawn, so the value is never false. |
| `black_box_warning` | boolean or null | Whether the drug has a boxed warning, from ChEMBL and the openFDA labels. **False means that no label that names the drug has a warning. It does not prove that the drug has none.** **Null means unknown, not "no warning".** See [Boxed warnings](#boxed-warnings). |
| `chembl_flags` | object or null | `withdrawn_flag` and `black_box_warning` as ChEMBL gives them. ChEMBL documents 0 as the default value of both, so 0 does not say that there is no warning. |
| `usan_stem` | string or null | USAN stem when available. |
| `molecular_formula` | string or null | Molecular formula from KEGG or ChEMBL. |
| `smiles` | string or null | Canonical SMILES. |
| `inchi` | string or null | Standard InChI. |
| `synonyms` | list of strings | Substance synonyms. See [Find a substance](#find-a-substance). |
| `brand_names` | list of strings | Brand names from national registries and FDA sources. |
| `country_ids` | object | Mapping from country code to lists of local registration identifiers. |
| `country_status` | object | Country code, then registration identifier, then the list of statuses that the registry gives. |
| `combinations` | list of objects | Products and labels that have this substance and others: `source`, `country`, `brand`, `id`, `status`, `substances`, and `boxed_warning` when the label has one. |
| `ipa` | object | Mapping from language code to IPA pronunciations when available. |
| `arpabet` | string or null | ARPABET pronunciation when available. |
| `synonym_pronunciations` | object | Pronunciations of synonyms of the row: the word in lower case, then its `ipa` and `arpabet`. `ipa` and `arpabet` of the row are only for `inn`. |
| `categories` | list of strings | Psychoactive or therapeutic categories. |
| `tripsit_summary` | string or null | Harm-reduction summary when available. |
| `conflicts` | object | Field name to the list of values that the sources do not agree on. Each item has `source` and `value`. When two ChEMBL molecules have one name, the last one fills the row. A record with the name of the row wins over one that came through a synonym. |
| `incomplete_sources` | object | Source name to `cut` (the harvest did not reach its end, lost rows, or the file has fewer bytes than its checkpoint records), `no_checkpoint` (no checkpoint of this dataset beside the file, so it may hold only a part), `old_checkpoint` (the checkpoint records no size, or fewer added rows than its total, so the file is not known to be whole), `absent` (no file) or `damaged` (a line was skipped, or had bytes that are not UTF-8). An absent file of `tripsit_drugs`, `erowid_substances`, `wiktionary_pronunciations` or `cmu_pronunciations` is not named: this package does not harvest them. Empty when the build had every other source. |

A combination product gives no brand name, identifier or warning to its single substances. It stands in their `combinations`, and in a row of its own when a source has one for the combination, for example EMA.

A Dutch product (`cbg_drugs`) joins on its substance name first, then on the same name in one spelling for Dutch and English. Only a spelling that one row has counts. So AMLODIPINEBESILAAT joins amlodipine besylate when that row exists.

Other products join on the ATC field, which has a code and an English name. The row must have both, and the English name must be that of the Dutch substance. So an epoetin with `B03XA01 - Erythropoietin` does not join EPOETIN BETA.

The salt rule of this step: a salt without a row of its own joins its parent substance, a salt in the ATC name must also stand in the Dutch name, and a product never joins the row of another salt. So a product of hydrocortisone sodium succinate does not join HYDROCORTISONE SODIUM PHOSPHATE. MYCOFENOLAATMOFETIL is not a salt of mycophenolic acid, so it does not join that row. A product that fails one of these checks joins no row.

A Swiss product (`swissmedic_drugs`) has an ATC code and the Latin names of its substances. It joins the row that has the code and the name of the substance, with or without its salt. A salt with a row of its own joins that row when its parent has the code. The list also has old codes that no row has. A product with one of these joins the row with its name, when that row has a code of the same main group (the first three characters).

When the code stands only at another substance, the product joins no row, because the name or the code is wrong. For example, some lisdexamfetamine products are in the list as dexamfetamine. This also refuses right names whose code stands at the row of a group or of a salt, for example epoetin alfa at EPOETIN BETA. The salt rule is the same as for the Dutch list. A product of two or more substances joins only the row of the combination with its code. A product without a substance joins no row. A harvest without the fields `atc_code` and `wirkstoffe` joins no product: harvest `swissmedic_drugs` again.

#### Find a substance

A name can be a synonym of its row: vitamin D3 stands in the row CHOLECALCIFEROL, and acetylsalicylic acid in the row ASPIRIN. Search `inn` and `synonyms`, and ignore the case.

```python
import json

def find(name, path="unified_drugs.jsonl"):
    with open(path, encoding="utf-8") as rows:
        for row in map(json.loads, rows):
            if name.lower() in (n.lower() for n in [row["inn"], *row["synonyms"]]):
                yield row
```

#### Boxed warnings

- `true`: ChEMBL reports a warning, or a label of the substance, or of one of its salts or forms, has one.
- `false`: the harvest of the openFDA labels is complete, at least one label of the substance was found, no label with a boxed warning names the substance (a label of a combination included, and a label that has it in its list of ingredients, also as a salt or metal of one word), and ChEMBL reports none for the substance or another form of it.
- `null`: unknown. The labels are absent or cut, or no label of the substance was found, or a label with a warning can be of this substance but the join is not certain, for example because two substances share the name or because the label gives only a list of ingredients, or ChEMBL reports a warning for another form of the substance. In the last two cases `conflicts` has the warning: the `name` on the label and its `labels` (openFDA `set_id`), or the `name` of the other form. A name from a list of ingredients has at most 10 `labels`.

Never show `null` as "no warning". 20,566 of the 33,563 openFDA labels with a boxed warning (61%, openFDA data of 2026-12-21) have no substance name, generic name or UNII. 20,486 of these have `spl_product_data_elements`, a text with the brand name and all ingredients. The text does not say which ingredient is active, so a label of this kind never gives `true`, and an inactive ingredient, for example mannitol, is `null` too. A salt or a metal of one word, for example calcium or tromethamine, is also a part of other names. When the word stands in such a text, the row is `null`, but `conflicts` does not show the label.

A harvest from before this field was stored has no `spl_product_data_elements`. Its labels without a name change no row, and `false` speaks only for the labels that have a name. Harvest `openfda_labels` again.

A label is joined on `substance_name` and UNII first, then on `generic_name` without the words of salts and dosage forms. The harvest is complete when `openfda_labels_checkpoint.json` beside it says so. Without that file, or when the labels file has a damaged line, no value is `false`.

### `unified_drugs_manifest.json`

The build writes this file beside the dataset, and the same content as `unified_drugs.manifest.json`, the name of earlier versions. Before the build replaces the dataset, it writes both as partial, with the source `unified_drugs` and the reason `stopped`, so a build that was stopped is not complete. It has `state` and `sources` in the form that `harvestkit.publish` reads, `missing_optional_sources`, the number of `rows`, `complete` (boolean), `incomplete_sources`, `damaged_lines` (for each source, how many lines were skipped and how many had bytes that are not UTF-8), and two counts of labels with a boxed warning that no row shows: `boxed_warning_labels_without_a_name` and `boxed_warning_labels_of_no_row`.

## How to generate it

Install the package and harvest the sources you need:

```bash
pip install pysubstance

# example: harvest core identifier sources
pysubstance-harvest chembl_drugs --output ~/.cache/metadatarr/scrapers/
pysubstance-harvest who_atc --output ~/.cache/metadatarr/scrapers/
pysubstance-harvest rxnorm_drugs --output ~/.cache/metadatarr/scrapers/
pysubstance-harvest openfda_labels --output ~/.cache/metadatarr/scrapers/

# then fold all harvested JSONL files into one unified dataset
python -m pysubstance.unified --output ~/.cache/metadatarr/scrapers/
```

A harvest is whole when its checkpoint is of this dataset, is at its end, records no loss, records the size of the file, no more bytes than the file has, and records every row as added. A file that you place by hand without a checkpoint is joined, but the build is partial. A file of the four other packages needs no checkpoint. Before you publish a folder that an older version built, build it again. harvestkit 0.1.3a1 and older record no size and can skip a letter that failed: a new build of such a folder is not enough, harvest it again with `--refresh`. The build finds such a harvest by its checkpoint, which records no size or not every row as added. Then the build is partial, and a labels harvest of this kind never gives `false`. One case passes: an old `grls_drugs` harvest that had stored no row before a current harvestkit resumed it.

`--input` names the folder of the harvested files. The default is `~/.cache/metadatarr/scrapers/`, also when `--output` names another folder. A harvest that did not reach its end is used as it is, with a warning, and the rows and the manifest name it.

The individual harvests are resumable. You can stop any harvester with Ctrl-C and rerun the same command to continue from the last checkpoint. Do not resume a harvest that harvestkit 0.1.3a1 or older started: it can skip years of labels. Use `--refresh`. A `grls_drugs` harvest that was killed during a write and then resumed records one added row too few, so the build is partial until you use `--refresh`. To harvest again, delete the files that the harvester names.

`fda_ndc`, `health_canada_drugs`, `pharmac_drugs` and `swissmedic_drugs` read one ZIP or workbook, and save it in the output folder. Each new harvest downloads it again. The new file takes the place of the saved one only after it was read, and the saved one stays as `<name>.old` (one copy). Two harvests can use the same folder at a time. When the site gives no file that can be read, the saved one is used, and a warning tells its date. The manifest says `complete` then too, so read the log. You can also place the file there by hand.

To read the saved file without a request, set `PYSUBSTANCE_USE_SAVED=1`. The same warning tells its date.

A harvest with `--refresh` (harvestkit 0.3) uses the saved file of the output folder in the same way.

Health Canada has two more addresses for its file. A file from one of these does not replace a saved file with a later `last_update_date`.

When a `--refresh` of `drugbank_open` lacks rows of the old file, the old file stays as `drugbank_open.jsonl.kept-1`, or the next free number, with a warning. This is so also for a drug that DrugBank removed, because a CSV file that was cut short looks the same.

## Worth publishing on Hugging Face?

Yes. The raw sources are public government and scientific databases. The unified view combines identifiers, structures, classifications, brand names, and country registrations into one normalized dataset that is useful for pharmacovigilance and medical informatics research. Review the terms of each source before redistribution.

## ML tasks served

- Drug-drug interaction prediction.
- Pharmacovigilance signal detection.
- Medical named entity recognition and relation extraction.
- ATC code prediction and drug classification.
- Drug repurposing candidate ranking.
- Medical question answering and entity normalization.
