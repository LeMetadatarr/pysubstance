#!/usr/bin/env python3
"""
Build a unified drugs dataset (1 row per INN/active ingredient) from the
drug-related JSONL files of a harvest folder.

An unknown value is null: ``withdrawn: null`` means that no source tells. When
two sources differ, the first value stays in the field and ``conflicts`` names
each value with its source. For ``withdrawn`` and ``black_box_warning`` a
warning wins over its absence.

Usage:
    python -m pysubstance.unified [--output DIR] [--input DIR] [--allow-partial]
"""

import argparse
import json
import os
import sys
from pathlib import Path


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def normalize(s: str) -> str:
    """Lightweight normalisation: strip whitespace + lowercase."""
    if not s:
        return ""
    return s.strip().lower()


def _is_complete(name: str, cache_dir: Path) -> bool:
    """Whether the harvest of ``name`` reached its end. No checkpoint: yes."""
    path = cache_dir / f"{name}_checkpoint.json"
    if not path.exists():
        return True
    return json.loads(path.read_text(encoding="utf-8")).get("cursor") is None


def load_jsonl(name: str, cache_dir: Path):
    """Yield dicts from {cache_dir}/{name}.jsonl.

    Raises:
        ValueError: a line is not whole JSON.
    """
    path = cache_dir / f"{name}.jsonl"
    if not path.exists():
        print(f"  [WARN] {path} not found — skipping", file=sys.stderr)
        return
    with open(path, "r", encoding="utf-8") as fh:
        for i, line in enumerate(fh):
            line = line.strip()
            if not line:
                continue
            try:
                yield json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValueError(f"{path}, line {i + 1}: not whole JSON ({exc})") from exc
            if i % 10_000 == 0 and i:
                print(f"    … {name}: {i:,} rows read", flush=True)


def _empty_entry(inn: str) -> dict:
    return {
        "inn": inn,
        "chembl_id": None,
        "rxcui": None,
        "kegg_id": None,
        "pubchem_cid": None,
        "atc_codes": [],
        "atc_hierarchy": None,
        "max_phase": None,
        "molecule_type": None,
        "first_approval": None,
        "withdrawn": None,
        "black_box_warning": None,
        "usan_stem": None,
        "molecular_formula": None,
        "smiles": None,
        "inchi": None,
        "synonyms": [],
        "brand_names": [],
        "country_ids": {},
        "country_status": {},
        "ipa": {},
        "arpabet": None,
        "categories": [],
        "tripsit_summary": None,
        "conflicts": {},
        "_origin": {},
    }


#: A warning of one source is never hidden by another source.
_WARNINGS = ("withdrawn", "black_box_warning")


def _flag(value):
    """True, False, or None for an unknown value. ChEMBL writes 1, 0 and -1."""
    if value == 1:
        return True
    return False if value == 0 else None


def _conflict(entry: dict, field: str, value, source: str, **more):
    found = entry["conflicts"].setdefault(field, [])
    item = {"source": source, "value": value, **more}
    if item not in found:
        found.append(item)


def _claim(entry: dict, field: str, value, source: str, fill: bool = True):
    """Set ``field`` when it is empty, and keep a different value visible.

    With ``fill=False`` the value is of another record, so it only stays visible.
    """
    if value is None or value == "":
        return
    held = entry[field]
    if held == value:
        return
    empty = held is None or held == ""
    if not empty:
        _conflict(entry, field, held, entry["_origin"][field])
    if not empty or not fill:
        _conflict(entry, field, value, source)
    if (empty and fill) or (field in _WARNINGS and value is True):
        entry[field] = value
        entry["_origin"][field] = source


def _claim_atc(entry: dict, codes, source: str):
    """Set the ATC codes when there are none, and keep other codes visible."""
    if not entry["atc_codes"]:
        entry["atc_codes"] = list(codes)
        return
    for code in codes:
        if code not in entry["atc_codes"]:
            _conflict(entry, "atc_codes", code, source)


def _index_alias(canonical: dict, shared: dict, entry: dict, alias: str, source: str):
    """Let ``alias`` find ``entry``. An alias of two substances finds neither."""
    key = normalize(alias)
    if not key:
        return
    owner = canonical.get(key) or shared.get(key)
    if owner is None:
        canonical[key] = entry
    elif owner is not entry:
        _conflict(entry, "synonyms", alias, source, shared_with=owner["inn"])
        if normalize(owner["inn"]) != key:
            _conflict(owner, "synonyms", alias, source, shared_with=entry["inn"])
            shared[key] = owner
            canonical.pop(key, None)


def _add_brand(entry: dict, brand: str):
    if brand and brand not in entry["brand_names"]:
        entry["brand_names"].append(brand)


def _add_country_id(entry: dict, country: str, id_val: str, status: str = ""):
    """Add a registration, with the status that the registry gives it."""
    if id_val and status:
        states = entry["country_status"].setdefault(country, {}).setdefault(id_val, [])
        if status not in states:
            states.append(status)
    if id_val:
        entry["country_ids"].setdefault(country, [])
        if id_val not in entry["country_ids"][country]:
            entry["country_ids"][country].append(id_val)


#: Every harvest that the build reads.
SOURCES = (
    "chembl_drugs", "rxnorm_drugs", "who_atc", "kegg_drugs", "ema_epar", "fda_ndc",
    "fda_orange_book", "ansm_drugs", "aemps_drugs", "anvisa_drugs", "titck_drugs",
    "swissmedic_drugs", "cbg_drugs", "pharmac_drugs", "pmda_drugs", "anmat_drugs",
    "grls_drugs", "openfda_labels", "tripsit_drugs", "erowid_substances",
    "wiktionary_pronunciations", "cmu_pronunciations",
)


# ---------------------------------------------------------------------------
# Main build
# ---------------------------------------------------------------------------

def build(cache_dir: Path, output_dir: Path, allow_partial: bool = False):
    """Fold the harvests in ``cache_dir`` into ``unified_drugs.jsonl``.

    Raises:
        FileNotFoundError: the folder has no harvest.
        ValueError: a harvest did not reach its end, or a line is not whole JSON.
    """
    present = [n for n in SOURCES if (cache_dir / f"{n}.jsonl").exists()]
    if not present:
        raise FileNotFoundError(f"no harvest in {cache_dir}")
    cut = [n for n in SOURCES if not _is_complete(n, cache_dir)]
    if cut and not allow_partial:
        raise ValueError(f"the harvest did not reach its end: {', '.join(cut)}. "
                         "Run it again, or accept the part with --allow-partial")
    if cut:
        print(f"  [WARN] only a part of: {', '.join(cut)}", file=sys.stderr)

    canonical: dict[str, dict] = {}  # normalized_name → entry dict
    shared: dict[str, dict] = {}  # alias of two or more substances → the first one

    # ------------------------------------------------------------------
    # Step 1: ChEMBL anchor
    # ------------------------------------------------------------------
    print("Step 1: Loading ChEMBL …")
    for row in load_jsonl("chembl_drugs", cache_dir):
        pref = row.get("pref_name") or ""
        if not pref:
            continue
        key = normalize(pref)
        synonyms = [n["name"] for n in row.get("synonyms", []) if n.get("name")]
        fields = {
            "chembl_id": row.get("chembl_id"),
            "max_phase": row.get("max_phase"),
            "molecule_type": row.get("molecule_type"),
            "first_approval": row.get("first_approval"),
            "withdrawn": _flag(row.get("withdrawn_flag")),
            "black_box_warning": _flag(row.get("black_box_warning")),
            "usan_stem": row.get("usan_stem"),
            "pubchem_cid": row.get("pubchem_cid"),
            "inchi": row.get("inchi"),
            "smiles": row.get("canonical_smiles"),
        }
        entry = canonical.get(key)
        fill = entry is None  # a second molecule with the same name fills nothing
        if entry is None:
            entry = canonical[key] = _empty_entry(pref)
        for field, value in fields.items():
            _claim(entry, field, value, "chembl_drugs", fill=fill)
        _claim_atc(entry, row.get("atc_classifications", []), "chembl_drugs")
        entry["synonyms"] += [n for n in synonyms if n not in entry["synonyms"]]
    # After all the preferred names, because a name wins over a synonym.
    for entry in list(canonical.values()):
        for syn in entry["synonyms"]:
            _index_alias(canonical, shared, entry, syn, "chembl_drugs")

    print(f"  ChEMBL anchor: {len(set(id(v) for v in canonical.values())):,} unique entries")

    # ------------------------------------------------------------------
    # Step 2: RxNorm (IN / PIN only)
    # ------------------------------------------------------------------
    print("Step 2: Loading RxNorm …")
    for row in load_jsonl("rxnorm_drugs", cache_dir):
        if row.get("tty") not in ("IN", "PIN"):
            continue
        name = row.get("name") or ""
        if not name:
            continue
        key = normalize(name)
        if key in canonical:
            e = canonical[key]
        else:
            e = canonical[key] = _empty_entry(name)
        _claim(e, "rxcui", row.get("rxcui"), "rxnorm_drugs")
        _claim_atc(e, row.get("atc_codes", []), "rxnorm_drugs")

    print(f"  After RxNorm: {len(set(id(v) for v in canonical.values())):,} unique entries")

    # ------------------------------------------------------------------
    # Step 3: WHO ATC (5th-level only = single substance)
    # ------------------------------------------------------------------
    print("Step 3: Loading WHO ATC …")
    for row in load_jsonl("who_atc", cache_dir):
        atc_code = row.get("atc_code", "")
        if len(atc_code) != 7:
            continue
        name = row.get("name") or ""
        if not name:
            continue
        key = normalize(name)
        hierarchy = {
            "level1": {"code": row.get("level1_code"), "name": row.get("level1_name")},
            "level2": {"code": row.get("level2_code"), "name": row.get("level2_name")},
            "level3": {"code": row.get("level3_code"), "name": row.get("level3_name")},
            "level4": {"code": row.get("level4_code"), "name": row.get("level4_name")},
        }
        if key not in canonical:
            e = _empty_entry(name)
            e["atc_codes"] = [atc_code]
            canonical[key] = e
        else:
            e = canonical[key]
            if atc_code not in e["atc_codes"]:
                e["atc_codes"].append(atc_code)
        if not e.get("atc_hierarchy"):
            e["atc_hierarchy"] = hierarchy

    print(f"  After WHO ATC: {len(set(id(v) for v in canonical.values())):,} unique entries")

    # ------------------------------------------------------------------
    # Step 4: KEGG IDs
    # ------------------------------------------------------------------
    print("Step 4: Loading KEGG …")
    for row in load_jsonl("kegg_drugs", cache_dir):
        names = row.get("names", [])
        for name in names:
            key = normalize(name)
            if key in canonical:
                e = canonical[key]
                _claim(e, "kegg_id", row.get("kegg_id"), "kegg_drugs")
                if e["kegg_id"] == row.get("kegg_id"):
                    _claim(e, "molecular_formula", row.get("formula"), "kegg_drugs")
                break

    # ------------------------------------------------------------------
    # Step 5: EMA EPAR
    # ------------------------------------------------------------------
    print("Step 5: Loading EMA EPAR …")
    for row in load_jsonl("ema_epar", cache_dir):
        inn = (row.get("inn_common_name") or row.get("active_substance") or "").strip()
        if not inn:
            continue
        key = normalize(inn)
        if key not in canonical:
            canonical[key] = _empty_entry(inn)
        e = canonical[key]
        if row.get("atc_code"):
            _claim_atc(e, [row["atc_code"]], "ema_epar")
        if row.get("product_number"):
            _add_country_id(e, "EU", str(row["product_number"]), row.get("authorisation_status") or "")

    print(f"  After EMA EPAR: {len(set(id(v) for v in canonical.values())):,} unique entries")

    # ------------------------------------------------------------------
    # Step 6: Country datasets → brand names + registration IDs
    # ------------------------------------------------------------------
    print("Step 6: Country registration datasets …")

    # --- USA: FDA NDC ---
    print("  fda_ndc …")
    for row in load_jsonl("fda_ndc", cache_dir):
        inn_raw = row.get("substance_name") or row.get("generic_name") or ""
        # substance_name can be semicolon-separated
        for inn in inn_raw.split(";"):
            inn = inn.strip()
            key = normalize(inn)
            if key in canonical:
                _add_brand(canonical[key], row.get("brand_name", "").strip())
                _add_country_id(canonical[key], "US", row.get("product_ndc"))
                break

    # --- USA: FDA Orange Book ---
    print("  fda_orange_book …")
    for row in load_jsonl("fda_orange_book", cache_dir):
        inn = (row.get("ingredient") or "").strip()
        key = normalize(inn)
        if key in canonical:
            _add_brand(canonical[key], (row.get("trade_name") or "").strip())
            _add_country_id(canonical[key], "US", row.get("appl_no"), row.get("drug_type") or "")

    # --- France: ANSM ---
    print("  ansm_drugs …")
    for row in load_jsonl("ansm_drugs", cache_dir):
        substances = row.get("substances", [])
        brand = (row.get("specialite_name") or "").strip()
        cis = row.get("cis_code")
        matched = False
        for sub in substances:
            if isinstance(sub, dict):
                sub_name = sub.get("name") or ""
            else:
                sub_name = str(sub)
            key = normalize(sub_name)
            if key in canonical:
                _add_brand(canonical[key], brand)
                _add_country_id(canonical[key], "FR", str(cis) if cis else None, row.get("status") or "")
                matched = True
                break

    # --- Spain: AEMPS ---
    print("  aemps_drugs …")
    for row in load_jsonl("aemps_drugs", cache_dir):
        inn = (row.get("vtm") or "").strip()
        key = normalize(inn)
        if key in canonical:
            _add_brand(canonical[key], (row.get("nombre") or "").strip())
            _add_country_id(canonical[key], "ES", row.get("nregistro"))

    # --- Brazil: ANVISA ---
    print("  anvisa_drugs …")
    for row in load_jsonl("anvisa_drugs", cache_dir):
        inn = (row.get("principio_ativo") or "").strip()
        key = normalize(inn)
        if key in canonical:
            _add_brand(canonical[key], (row.get("nome_produto") or "").strip())
            _add_country_id(canonical[key], "BR", row.get("numero_registro"), row.get("situacao") or "")

    # --- Turkey: TITCK ---
    print("  titck_drugs …")
    for row in load_jsonl("titck_drugs", cache_dir):
        inn = (row.get("atc_adi") or "").strip()
        key = normalize(inn)
        if key in canonical:
            _add_brand(canonical[key], (row.get("ilac_adi") or "").strip())
            _add_country_id(canonical[key], "TR", str(row["barkod"]) if row.get("barkod") else None)

    # --- Switzerland: Swissmedic (heilmittelcode = ATC, match by ATC) ---
    print("  swissmedic_drugs …")
    # Build ATC → entry index for swissmedic
    atc_to_entries: dict[str, list] = {}
    for e in {id(v): v for v in canonical.values()}.values():
        for atc in e.get("atc_codes", []):
            atc_to_entries.setdefault(atc, []).append(e)
    for row in load_jsonl("swissmedic_drugs", cache_dir):
        atc = (row.get("heilmittelcode") or "").strip()
        brand = (row.get("bezeichnung") or "").strip()
        zul = row.get("zulassungsnummer")
        for e in atc_to_entries.get(atc, []):
            _add_brand(e, brand)
            _add_country_id(e, "CH", str(zul) if zul else None)

    # --- Netherlands: CBG ---
    print("  cbg_drugs …")
    for row in load_jsonl("cbg_drugs", cache_dir):
        subs = row.get("werkzamestoffen") or ""
        brand = (row.get("productnaam") or "").strip()
        reg = row.get("registratienummer")
        atc = (row.get("atc") or "").strip()
        matched = False
        # Try substance name first
        for sub in (subs if isinstance(subs, list) else [subs]):
            key = normalize(str(sub))
            if key in canonical:
                _add_brand(canonical[key], brand)
                _add_country_id(canonical[key], "NL", str(reg) if reg else None)
                matched = True
                break
        if not matched and atc:
            for e in atc_to_entries.get(atc, []):
                _add_brand(e, brand)
                _add_country_id(e, "NL", str(reg) if reg else None)

    # --- Sweden: FASS (no INN — skip matching) ---
    # fass_drugs has no reliable INN field; skip

    # --- New Zealand: PHARMAC ---
    print("  pharmac_drugs …")
    for row in load_jsonl("pharmac_drugs", cache_dir):
        inn = (row.get("chemical") or "").strip()
        key = normalize(inn)
        if key in canonical:
            _add_brand(canonical[key], (row.get("brand") or "").strip())
            _add_country_id(canonical[key], "NZ", str(row["pharmacode"]) if row.get("pharmacode") else None)

    # --- Japan: PMDA ---
    print("  pmda_drugs …")
    for row in load_jsonl("pmda_drugs", cache_dir):
        inn = (row.get("nonproprietary_name") or "").strip()
        key = normalize(inn)
        if key in canonical:
            _add_brand(canonical[key], (row.get("brand_name") or "").strip())

    # --- Chile: ISP (no INN — skip) ---

    # --- Argentina: ANMAT ---
    print("  anmat_drugs …")
    for row in load_jsonl("anmat_drugs", cache_dir):
        inn = (row.get("nombre_generico") or "").strip()
        key = normalize(inn)
        if key in canonical:
            _add_brand(canonical[key], (row.get("nombre_comercial") or "").strip())
            _add_country_id(canonical[key], "AR", row.get("numero_certificado"))

    # --- Russia: GRLS ---
    print("  grls_drugs …")
    for row in load_jsonl("grls_drugs", cache_dir):
        inn = (row.get("inn_mnn") or "").strip()
        key = normalize(inn)
        if key in canonical:
            _add_brand(canonical[key], (row.get("trade_name") or "").strip())
            _add_country_id(canonical[key], "RU", row.get("reg_number"))

    # --- Italy: CODIFA (no INN — skip) ---

    # --- OpenFDA labels (extra brand name source) ---
    print("  openfda_labels …")
    for row in load_jsonl("openfda_labels", cache_dir):
        substances = row.get("substance_name") or []
        inn = (row.get("generic_name") or (substances[0] if len(substances) == 1 else "")).strip()
        key = normalize(inn)
        if key in canonical:
            _add_brand(canonical[key], (row.get("brand_name") or "").strip())
            if row.get("boxed_warning"):
                _claim(canonical[key], "black_box_warning", True, "openfda_labels")

    print(f"  After country datasets: {len(set(id(v) for v in canonical.values())):,} unique entries")

    # ------------------------------------------------------------------
    # Step 7: TripSit + Erowid (add new psychoactive entries)
    # ------------------------------------------------------------------
    print("Step 7: TripSit + Erowid …")
    for row in load_jsonl("tripsit_drugs", cache_dir):
        name = row.get("pretty_name") or row.get("slug") or ""
        if not name:
            continue
        key = normalize(name)
        if key not in canonical:
            e = _empty_entry(name)
            canonical[key] = e
            for alias in row.get("aliases", []):
                _index_alias(canonical, shared, e, alias, "tripsit_drugs")
        else:
            e = canonical[key]
        e["categories"] += [c for c in row.get("categories", []) if c not in e["categories"]]
        props = row.get("properties") or {}
        _claim(e, "tripsit_summary", props.get("summary") or row.get("summary"), "tripsit_drugs")

    for row in load_jsonl("erowid_substances", cache_dir):
        name = row.get("name") or ""
        if not name:
            continue
        key = normalize(name)
        if key not in canonical:
            e = _empty_entry(name)
            canonical[key] = e
            for alias in row.get("other_names", []):
                _index_alias(canonical, shared, e, alias, "erowid_substances")
        else:
            e = canonical[key]
        if row.get("family") and not e["categories"]:
            e["categories"] = [row["family"]]
        if not e["tripsit_summary"] and row.get("description"):
            e["tripsit_summary"] = row["description"]

    # ------------------------------------------------------------------
    # Step 8: Pronunciations
    # ------------------------------------------------------------------
    print("Step 8: Pronunciations …")
    for row in load_jsonl("wiktionary_pronunciations", cache_dir):
        key = normalize(row.get("term", ""))
        if key in canonical:
            lang = row.get("language") or "und"
            ipa_list = row.get("ipa", [])
            if ipa_list:
                canonical[key].setdefault("ipa", {})[lang] = ipa_list

    for row in load_jsonl("cmu_pronunciations", cache_dir):
        key = normalize(row.get("term", ""))
        if key in canonical:
            if not canonical[key].get("arpabet"):
                canonical[key]["arpabet"] = row.get("arpabet")

    # ------------------------------------------------------------------
    # Step 9: Deduplicate and write
    # ------------------------------------------------------------------
    print("Step 9: Deduplicating and writing …")
    rows_out = list({id(e): e for e in canonical.values()}.values())
    for entry in rows_out:
        del entry["_origin"]
        # A later source can confirm a code that was in doubt.
        codes = [c for c in entry["conflicts"].pop("atc_codes", []) if c["value"] not in entry["atc_codes"]]
        if codes:
            entry["conflicts"]["atc_codes"] = codes

    output_path = output_dir / "unified_drugs.jsonl"
    partial = output_dir / "unified_drugs.jsonl.tmp"
    with open(partial, "w", encoding="utf-8") as fh:
        for row in rows_out:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
    os.replace(partial, output_path)

    # ------------------------------------------------------------------
    # Stats
    # ------------------------------------------------------------------
    total = len(rows_out)
    has_chembl = sum(1 for r in rows_out if r.get("chembl_id"))
    has_atc = sum(1 for r in rows_out if r.get("atc_codes"))
    has_brand = sum(1 for r in rows_out if r.get("brand_names"))
    has_ipa = sum(1 for r in rows_out if r.get("ipa"))

    print()
    print("=" * 50)
    print(f"Output: {output_path}")
    print(f"Total unique drugs:        {total:>8,}")
    print(f"  With ChEMBL ID:          {has_chembl:>8,}")
    print(f"  With ATC code:           {has_atc:>8,}")
    print(f"  With brand names:        {has_brand:>8,}")
    print(f"  With IPA pronunciation:  {has_ipa:>8,}")
    print(f"  With a conflict:         {sum(1 for r in rows_out if r['conflicts']):>8,}")
    print(f"  Withdrawn is unknown:    {sum(1 for r in rows_out if r['withdrawn'] is None):>8,}")
    print("=" * 50)


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def main(argv=None) -> None:
    parser = argparse.ArgumentParser(description="Build unified drugs JSONL dataset")
    parser.add_argument(
        "--output",
        default=os.path.expanduser("~/.cache/metadatarr/scrapers/"),
        help="Directory to write unified_drugs.jsonl (default: ~/.cache/metadatarr/scrapers/)",
    )
    parser.add_argument("--input", help="Directory with the harvested JSONL files (default: the --output directory)")
    parser.add_argument("--allow-partial", action="store_true",
                        help="Accept a harvest that did not reach its end")
    args = parser.parse_args(argv)

    output_dir = Path(args.output)
    output_dir.mkdir(parents=True, exist_ok=True)
    build(Path(args.input or args.output), output_dir, allow_partial=args.allow_partial)


if __name__ == "__main__":
    main()
