# Dataset

## What this repo produces

`pysubstance` harvests pharmaceutical and drug-registry data from 26 public sources. The sources include national drug registries (AEMPS, ANSM, ANVISA, CBG, ISP, PHARMAC, ANMAT, Health Canada, Swissmedic, TITCK, GRLS, Codifa, FASS, PMDA), FDA sources (NDC, Orange Book, openFDA labels), WHO classifications (ATC and INN), RxNorm, DailyMed, ChEMBL, KEGG, DrugBank Open Data, PubChem, and EMA EPAR.

Each harvester writes one JSONL file in the output directory. The package also provides `pysubstance.unified`, which reads the raw JSONL files and builds one normalized file named `unified_drugs.jsonl`. The unified file has one row per International Nonproprietary Name (INN) or active ingredient, joined on ChEMBL as the anchor and enriched with identifiers and brand names from the other sources.

## Dataset format

### Raw harvesters

Each raw harvester emits one row per source record. The exact schema depends on the source. Examples include:

- `chembl_drugs`: `chembl_id`, `pref_name`, `max_phase`, `molecule_type`, `first_approval`, `atc_classifications`, `usan_stem`, `withdrawn_flag`, `synonyms`, `pubchem_cid`, `inchi`, `canonical_smiles`.
- `openfda_labels`: `set_id`, `brand_name`, `generic_name`, `manufacturer_name`, `product_type`, `route`, `substance_name`, `ndc`, `rxcui`, `indications_and_usage`, `warnings`, `boxed_warning`.
- `fda_ndc`: `product_ndc`, `generic_name`, `brand_name`, `labeler_name`, `dosage_form`, `route`, `substance_name`, `marketing_start_date`.
- `who_atc`: `atc_code`, `name`, `ddd`, `uom`, `adm_r`, `level1_code`, `level1_name`, `level2_code`, `level2_name`, `level3_code`, `level3_name`, `level4_code`, `level4_name`.
- `pubchem_compounds`: `cid`, `iupac_name`, `molecular_formula`, `molecular_weight`, `canonical_smiles`, `inchi`, `inchikey`, `charge`, `xlogp`, `exact_mass`, `synonyms`.

Inspect the source module or the JSONL file for the full schema of a given harvester.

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
| `withdrawn` | boolean or null | Whether ChEMBL marks the drug as withdrawn. Null means that no source tells. |
| `black_box_warning` | boolean or null | Whether the drug has a boxed warning, from ChEMBL and the openFDA labels. See [Boxed warnings](#boxed-warnings). |
| `usan_stem` | string or null | USAN stem when available. |
| `molecular_formula` | string or null | Molecular formula from KEGG or ChEMBL. |
| `smiles` | string or null | Canonical SMILES. |
| `inchi` | string or null | Standard InChI. |
| `synonyms` | list of strings | Substance synonyms. |
| `brand_names` | list of strings | Brand names from national registries and FDA sources. |
| `country_ids` | object | Mapping from country code to lists of local registration identifiers. |
| `country_status` | object | Country code, then registration identifier, then the list of statuses that the registry gives. |
| `combinations` | list of objects | Products and labels that have this substance and others: `source`, `country`, `brand`, `id`, `status`, `substances`, and `boxed_warning` when the label has one. |
| `ipa` | object | Mapping from language code to IPA pronunciations when available. |
| `arpabet` | string or null | ARPABET pronunciation when available. |
| `categories` | list of strings | Psychoactive or therapeutic categories. |
| `tripsit_summary` | string or null | Harm-reduction summary when available. |
| `conflicts` | object | Field name to the list of values that the sources do not agree on. Each item has `source` and `value`. |
| `incomplete_sources` | object | Source name to `cut` (the harvest did not reach its end) or `absent` (no file). Empty when the build had every source. |

A combination product gives no brand name, identifier or warning to its single substances. It stands only in `combinations`.

#### Boxed warnings

- `true`: ChEMBL reports a warning, or a label of the substance, or of one of its salts or forms, has one.
- `false`: ChEMBL reports no warning, and no label that was read contradicts it.
- `null`: no source tells, or a label with a warning can be of this substance but the join is not certain. The label then stands in `conflicts`, with its `name` and its `labels` (openFDA `set_id`).

A label is joined on `substance_name` and UNII first, then on `generic_name` without the words of salts and dosage forms. When `openfda_labels` is in `incomplete_sources`, `false` tells only what ChEMBL reports.

### `unified_drugs.manifest.json`

The build writes this file beside the dataset. It has the number of `rows`, `complete` (boolean), `incomplete_sources`, and two counts of labels with a boxed warning that no row shows: `boxed_warning_labels_without_a_name` and `boxed_warning_labels_of_no_row`.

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

`--input` names another folder for the harvested files. The build stops when a harvest did not reach its end. `--allow-partial` accepts it, and the rows and the manifest then name the cut source.

The individual harvests are resumable. You can stop any harvester with Ctrl-C and rerun the same command to continue from the last checkpoint.

## Worth publishing on Hugging Face?

Yes. The raw sources are public government and scientific databases. The unified view combines identifiers, structures, classifications, brand names, and country registrations into one normalized dataset that is useful for pharmacovigilance and medical informatics research. Review the terms of each source before redistribution.

## ML tasks served

- Drug-drug interaction prediction.
- Pharmacovigilance signal detection.
- Medical named entity recognition and relation extraction.
- ATC code prediction and drug classification.
- Drug repurposing candidate ranking.
- Medical question answering and entity normalization.
