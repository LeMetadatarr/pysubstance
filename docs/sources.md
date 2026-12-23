# Sources
<!-- agent-hint
covers: harvester list, sites, row fields, real-data checks
source: pysubstance/harvest/
generated: no
verify: python ../.github/scripts/check_examples.py
see: dataset.md
-->

The name in the first column is the argument of `pysubstance-harvest`, and the name of the file.

| Name | Source | Joined by [`unified`](dataset.md) |
| :--- | :--- | :--- |
| `aemps_drugs` | Spain, AEMPS CIMA | yes |
| `anmat_drugs` | Argentina, ANMAT list on datos.salud.gob.ar | yes |
| `ansm_drugs` | France, public drug database | yes |
| `anvisa_drugs` | Brazil, ANVISA open data | yes |
| `cbg_drugs` | Netherlands, CBG-MEB | yes |
| `chembl_drugs` | ChEMBL molecules that have synonyms | yes |
| `codifa_drugs` | Italy, codifa.it | no |
| `dailymed_names` | USA, DailyMed drug names and label titles | no |
| `drugbank_open` | DrugBank open data CSV | UNII names only |
| `ema_epar` | EU, EMA medicines report | yes |
| `fass_drugs` | Sweden, fass.se | no |
| `fda_ndc` | USA, FDA National Drug Code directory | yes |
| `fda_orange_book` | USA, FDA Orange Book | yes |
| `grls_drugs` | Russia, GRLS | yes |
| `health_canada_drugs` | Canada, Drug Product Database | no |
| `isp_drugs` | Chile, ISP list of products for direct sale only | no |
| `kegg_drugs` | KEGG DRUG | yes |
| `openfda_labels` | USA, openFDA drug labels | yes |
| `pharmac_drugs` | New Zealand, PHARMAC schedule, community medicines | yes |
| `pmda_drugs` | Japan, PMDA list of approved drugs (English) | yes |
| `pubchem_compounds` | PubChem | no |
| `rxnorm_drugs` | USA, NLM RxNorm, ten term types | yes, `IN` and `PIN` |
| `swissmedic_drugs` | Switzerland, Swissmedic extended list | yes |
| `titck_drugs` | Turkey, TITCK, active products only | yes |
| `who_atc` | WHO Collaborating Centre ATC/DDD index | yes |
| `who_inn` | NCATS Inxight Drugs (names of types INN, USAN, BAN, JAN) | UNII names only |

## Fields

| Name | Fields of a row |
| :--- | :--- |
| `aemps_drugs` | `nregistro`, `nombre`, `laboratorio_titular`, `laboratorio_comercializador`, `vias_administracion`, `forma_farmaceutica`, `vtm`, `dosis`, `comercializado`, `receta`, `generico`, `huerfano`, `language`, `source` |
| `anmat_drugs` | `nombre_comercial`, `nombre_generico`, `laboratorio_titular`, `concentracion`, `forma_farmaceutica`, `presentacion`, `numero_certificado`, `language`, `source_url` |
| `ansm_drugs` | `cis_code`, `specialite_name`, `dosage_form`, `route`, `status`, `commercialisation_status`, `holders`, `substances` (`code`, `name`, `dosage`, `nature`, `link`), `language`, `source` |
| `anvisa_drugs` | `tipo_produto`, `nome_produto`, `data_finalizacao`, `categoria_regulatoria`, `numero_registro`, `data_vencimento`, `numero_processo`, `classe_terapeutica`, `empresa_detentora`, `situacao`, `principio_ativo` |
| `cbg_drugs` | `registratienummer`, `productnaam`, `inschrijvingsdatum`, `handelsvergunninghouder`, `afleverstatus`, `farmaceutischevorm`, `atc`, `werkzamestoffen`, `language` |
| `chembl_drugs` | `chembl_id`, `pref_name`, `max_phase`, `molecule_type`, `first_approval`, `atc_classifications`, `usan_stem`, `usan_stem_definition`, `oral`, `parenteral`, `topical`, `withdrawn_flag`, `black_box_warning`, `synonyms` (`name`, `syn_type`, `language`), `pubchem_cid`, `inchi`, `canonical_smiles` |
| `codifa_drugs` | `brand_name`, `slug`, `href`, `letter`, `language`, `source`, and `principio_attivo`, `classe_terapeutica`, `atc`, `forma_farmaceutica` when the page has them |
| `dailymed_names` | `name_type`, `drug_name`, `source`, and `setid`, `published_date` for a label title |
| `drugbank_open` | `drugbank_id`, `name`, `cas_number`, `unii`, `synonyms`, `standard_inchi`, `standard_inchi_key`, `smiles`, `formula`, `groups`, `atc_codes`, `description`, `indication`, `pharmacodynamics`, `mechanism_of_action`, `food_interactions`, `categories` |
| `ema_epar` | `medicine_name`, `inn_common_name`, `active_substance`, `product_number`, `authorisation_status`, `atc_code` (ATCvet for a veterinary medicine), `therapeutic_area`, `date_of_authorisation`, `generic`, `orphan`, `biosimilar`, `url` |
| `fass_drugs` | `trade_name`, `dosage_form`, `manufacturer`, `npl_id`, `product_url`, `language` |
| `fda_ndc` | `product_ndc`, `generic_name`, `brand_name`, `brand_name_suffix`, `labeler_name`, `product_type`, `dosage_form`, `route`, `marketing_category`, `application_number`, `substance_name`, `active_numerator_strength`, `active_ingred_unit`, `pharm_classes`, `deaschedule`, `marketing_start_date`, `marketing_end_date`, `listing_record_certified_through` |
| `fda_orange_book` | `ingredient`, `dosage_form`, `route`, `trade_name`, `applicant`, `strength`, `appl_type`, `appl_no`, `product_no`, `te_code`, `approval_date`, `rld`, `rs`, `drug_type`, `applicant_full_name` |
| `grls_drugs` | `reg_number`, `trade_name`, `inn_mnn`, `manufacturer`, `country`, `form`, `dosage`, `query_letter`, `language`, `source` |
| `health_canada_drugs` | `drug_code`, `drug_identification_number`, `brand_name`, `descriptor`, `class_name`, `company_name`, `number_of_ais`, `last_update_date`, `status`, `dosage_forms`, `active_ingredients` (`ingredient_name`, `ingredient_name_f`, `strength`, `strength_unit`, `dosage_unit`) |
| `isp_drugs` | `numero_registro`, `nombre_producto`, `titular`, `condicion_venta`, `language` |
| `kegg_drugs` | `kegg_id`, `names`, `tags`, `formula`, `drug_class`, `name_raw` |
| `openfda_labels` | `set_id`, `id`, `effective_time`, `brand_name`, `generic_name`, `manufacturer_name`, `product_type`, `route`, `substance_name`, `unii`, `application_number`, `rxcui`, `ndc`, `spl_id`, `indications_and_usage`, `warnings`, `boxed_warning`, `dosage_and_administration`, `drug_interactions`, `adverse_reactions`, `description`, `active_ingredient`, `inactive_ingredient`, `spl_product_data_elements` |
| `pharmac_drugs` | `chemical`, `presentation`, `brand`, `pharmacode`, `nzmt_ctpp_id`, `subsidy`, `fully_subsidised`, `language` |
| `pmda_drugs` | `brand_name`, `nonproprietary_name`, `approved_in`, `language`, `country` |
| `pubchem_compounds` | `cid`, `iupac_name`, `molecular_formula`, `molecular_weight`, `canonical_smiles`, `inchi`, `inchikey`, `charge`, `xlogp`, `exact_mass`, `synonyms` (the first 20) |
| `rxnorm_drugs` | `rxcui`, `name`, `tty`, `atc_codes` (for `IN` only) |
| `swissmedic_drugs` | `zulassungsnummer`, `bezeichnung`, `zulassungsinhaber`, `heilmittelcode`, `abgabekategorie`, `erstzulassung`, `atc_code`, `wirkstoffe` (Latin names), `language` |
| `titck_drugs` | `ilac_adi`, `barkod`, `atc_kodu`, `atc_adi`, `firma_adi`, `recete_turu`, `durumu`, `language` |
| `who_atc` | `atc_code`, `name`, `ddd`, `uom`, `adm_r`, `note`, and `level1_code`, `level1_name` to `level4_code`, `level4_name` |
| `who_inn` | `unii`, `preferred_name`, `names` (`name`, `name_type`, `language`), `codes` (`code`, `code_system`, the first 10), `substance_class`, `status` |

A `grls_drugs` row has no id. The harvester searches by one letter at a time, so one drug can come back more than once. `query_letter` tells which search gave the row.

`withdrawn_flag` and `black_box_warning` of `chembl_drugs` are as ChEMBL gives them, and 0 is the default value there. So 0 does not say that a drug has no warning or was not withdrawn. A `boxed_warning` that is null in `openfda_labels` tells about that label only. An absent value in any file means unknown, never safe.

## Doses and strengths

| Name | Value | Unit |
| :--- | :--- | :--- |
| `who_atc` | `ddd` | `uom`, and `adm_r` for the route |
| `fda_ndc` | `active_numerator_strength` | `active_ingred_unit` |
| `health_canada_drugs` | `strength` | `strength_unit`. The row lacks the amount that the strength refers to: the extract gives a number for `dosage_unit`, for example 5 for "250 MG in 5 ML", and the harvester does not keep it. Do not calculate a concentration from this row |

`fda_orange_book`, `aemps_drugs`, `ansm_drugs`, `anmat_drugs` and `grls_drugs` give a strength as text of the source, in `strength`, `dosis`, `dosage`, `concentracion` and `dosage`.

The `dosage` of `ansm_drugs` lacks its reference amount: "1 g" can be for 100 g of ointment. A `who_atc` row has only the first DDD of the substance. The DDD of another route is not in the file.

## Real data behind each parser

Each parser runs in the tests against short good and damaged answers. The table tells what real data it also ran on, as the authors recorded it. The tests do not repeat this.

| Harvester | Real data |
| :--- | :--- |
| `aemps_drugs`, `anmat_drugs`, `ansm_drugs`, `anvisa_drugs`, `cbg_drugs`, `chembl_drugs`, `dailymed_names`, `ema_epar`, `fass_drugs`, `fda_ndc`, `fda_orange_book`, `isp_drugs`, `openfda_labels`, `pharmac_drugs`, `pmda_drugs`, `swissmedic_drugs`, `titck_drugs` | Live answers of the site |
| `pubchem_compounds`, `rxnorm_drugs`, `who_atc` | Live answers for the first page or group only |
| `health_canada_drugs` | A whole extract from the Wayback Machine. The site itself did not answer |
| `drugbank_open`, `grls_drugs`, `kegg_drugs`, `who_inn` | None, so check the rows before you use them |
| `codifa_drugs` | Gives no rows: the site lists no drugs in its pages, and the harvest stops with an error |

---
[← Prev](harvest.md) · [Home](index.md) · [Next →](dataset.md)
