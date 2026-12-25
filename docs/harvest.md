# Harvest
<!-- agent-hint
covers: install, command line, resume, refresh, saved files, network
source: pysubstance/harvest/__init__.py, pysubstance/harvest/_checks.py
generated: no
verify: python ../.github/scripts/check_examples.py
see: sources.md
-->

## Install

The package is not on PyPI. It needs Python 3.11 or later.

```bash
git clone https://github.com/LeMetadatarr/pysubstance
cd pysubstance
uv venv
source .venv/bin/activate
uv pip install --prerelease=allow -e .
```

| Extra | Adds |
| :--- | :--- |
| `stealth` | `unblock_requests`. When it is installed, 14 harvesters send their requests through its `CloudflareSession` |
| `hf` | `datasets`, `huggingface_hub` and `pyarrow`, to publish a file |

To add an extra, name it in the last command, for example `uv pip install --prerelease=allow -e ".[stealth]"`.

## Command line

```bash
pysubstance-harvest --list
pysubstance-harvest aemps_drugs --output data
pysubstance-harvest drugbank_open --csv drugbank_open.csv --output data
pysubstance-harvest aemps_drugs --help
```

The second command sends requests to the Spanish registry. `--list`, or no argument, prints the 26 names. An unknown name ends with exit code 2. `--help` alone prints the usage and the names. After a name, it prints the options of that harvester.

| Option | Default | Effect |
| :--- | :--- | :--- |
| `--output` | `~/.cache/metadatarr/scrapers` | Folder of the files |
| `--delay` | by harvester | Seconds between requests |
| `--limit` | 0, no limit | Stop after the page that brings the file to this number of rows |
| `--refresh` | off | Collect all again, and replace the file when that is complete |
| `--accept-gap` | off | Go on when the file lacks rows that the checkpoint records |
| `--csv` | | `drugbank_open` only: read a downloaded CSV file |
| `-v` | off | Debug messages |

The harvest of `name` writes `name.jsonl`, `name_checkpoint.json` and `name_manifest.json`. The [harvestkit documentation](https://github.com/LeMetadatarr/harvestkit/blob/dev/docs/run.md) tells the rules of resume, refresh and damaged files.

## Resume and failures

A harvest stops at a failed request, or at an answer that has another layout than the parser expects. The command ends with an error. The next run continues from the last page that was written. A run of a complete harvest fetches nothing: use `--refresh` to collect again.

Do not resume a harvest that harvestkit 0.1.5a1 or older started. Run it with `--refresh`. A resumed `openfda_labels` harvest can skip years of labels, and an old `grls_drugs` harvest can lack a letter whose request failed.

A harvester without a row ID, whose checkpoint is gone, renames its file to `name.jsonl.kept-1`, or the next free number, with a warning, and a plain run collects it whole. This also applies to rows that you put in the file before the first run. If that run stops before its first page, the rows are only in the `.kept-N` file until a run succeeds.

A harvest with failed items, or with a gap that `--accept-gap` accepted, stays partial. A plain run of it says `already complete` and does not repair it. Only `--refresh` does.

When a `--refresh` lacks rows of the old file, the old file stays as `name.jsonl.kept-1`, or the next free number, with a warning. This holds for each harvester. A harvester without a row id (most of them) also counts a changed row as lost, so most of its refreshes keep a full old copy. A drug that DrugBank removed looks the same as a CSV file that was cut short, so `drugbank_open` keeps the old file then too.

The [unified build](dataset.md#manifest) names a harvest of harvestkit 0.1.5a1 or older `old_checkpoint`, `no_checkpoint` or, when it did not reach its end, `cut`. Collect it again with `--refresh`. One case is not found: a `grls_drugs` harvest that had stored no row before a later harvestkit resumed it. With `--refresh`, a harvester with a row id, such as `openfda_labels`, keeps the old rows that the source no longer gives.

When a `grls_drugs` run is killed while it writes, the next run records fewer added rows than the file has, and the build names the harvest `old_checkpoint`. Run it with `--refresh`. If that `--refresh` is killed, run `--refresh` again. This run continues the stopped one, so when the build still names `grls_drugs`, run `--refresh` once more.

`aemps_drugs` and `openfda_labels` send a failed request again before they stop. The other harvesters do not.

| Harvester | A run continues at |
| :--- | :--- |
| `codifa_drugs`, `fass_drugs`, `grls_drugs` | the letter |
| `openfda_labels` | the page of the month |
| `aemps_drugs`, `chembl_drugs`, `dailymed_names`, `who_inn`, `kegg_drugs`, `rxnorm_drugs` | the page or batch |
| `pubchem_compounds` | the block of 10,000 compound numbers |
| All others | the start |

## Saved bulk files

`fda_ndc`, `health_canada_drugs`, `pharmac_drugs` and `swissmedic_drugs` read one ZIP file or workbook, and save it in the output folder. Each new harvest downloads it again. The new file takes the place of the saved one only after it was read, and the saved one stays as `<name>.old` (one copy). Run only one harvest of a name at a time in a folder. A second one is not stopped, and it can write the same rows again. Only the saved file is safe then. Harvests of different names can share a folder.

When the site gives no file that can be read, the harvester uses the saved one, and a warning tells its date. The manifest says `complete` then too, so read the log. You can also put the file there by hand. `--refresh` uses the saved file of the output folder in the same way.

With `PYSUBSTANCE_USE_SAVED=1`, a whole saved file is read without a request. When there is no saved file, the harvester downloads one. This example reads an invented extract and sends no request.

```python
import os
import zipfile
from pathlib import Path

from pysubstance.harvest.fda_ndc import COLUMNS, FdaNdcSource

folder = Path("saved")
folder.mkdir()
product = dict.fromkeys(COLUMNS, "")
product.update(product_ndc="0000-0001", substance_name="EXAMPLINIB",
               active_numerator_strength="5", active_ingred_unit="mg/1")
with zipfile.ZipFile(folder / "_fda_ndc.zip", "w") as extract:
    extract.writestr("product.txt", "\t".join(COLUMNS.values()) + "\n" +
                     "\t".join(product[field] for field in COLUMNS) + "\n")

os.environ["PYSUBSTANCE_USE_SAVED"] = "1"
print(FdaNdcSource().run(folder))
print((folder / "fda_ndc.jsonl").read_text().count("EXAMPLINIB"))
```

```text
1
1
```

Health Canada has two more addresses for its file. A file from one of these does not replace a saved file with a later `last_update_date`. When the site gives no file and none is saved, the harvester takes the latest copy of the Wayback Machine. It searches for this copy over plain `http`.

`drugbank_open` needs a free DrugBank account to download. Without `--csv` it tries the download, and stops with these instructions when the answer is not the CSV file.

## Network

The harvesters need no API key. These ones do not check the TLS certificate of the site, so a machine between you and the site can change the data: `aemps_drugs`, `anmat_drugs`, `ansm_drugs`, `anvisa_drugs`, `cbg_drugs`, `codifa_drugs`, `fass_drugs`, `grls_drugs`, `isp_drugs`, `swissmedic_drugs`, `titck_drugs`.

The terms of service of each source are your concern.

---
[← Prev](index.md) · [Home](index.md) · [Next →](sources.md)
