# pysubstance
<!-- agent-hint
covers: overview, install, first use
source: pyproject.toml, pysubstance/
generated: no
verify: python ../.github/scripts/check_examples.py
see: docs/index.md
-->

Harvesters for 26 drug registries and drug databases: national registries, the WHO ATC index, the FDA, EMA, RxNorm, ChEMBL, KEGG, DrugBank and PubChem. Each harvester writes one JSONL file with [harvestkit](https://github.com/LeMetadatarr/harvestkit). `pysubstance.unified` joins 20 of these files into one file with a row for each substance.

Do not use the data to decide on a dose or a treatment. It comes from parsers of public pages and files, and a value can be absent or wrong. An absent value means unknown, never safe.

## Install

The package is not on PyPI. Install it from a clone.

```bash
git clone https://github.com/LeMetadatarr/pysubstance
cd pysubstance
uv venv
source .venv/bin/activate
uv pip install --prerelease=allow -e .
```

## Usage

```bash
pysubstance-harvest --list
pysubstance-harvest who_atc --output data
python -m pysubstance.unified --input data --output data
```

The second command sends requests to the WHO ATC index.

## Documentation

See [docs](docs/index.md).

## License

The code is Apache-2.0. Each source has its own terms for its data.
