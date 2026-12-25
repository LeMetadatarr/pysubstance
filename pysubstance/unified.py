#!/usr/bin/env python3
"""
Build a unified drugs dataset (1 row per INN/active ingredient) from the
drug-related JSONL files of a harvest folder.

An unknown value is null: ``withdrawn: null`` means that no source tells. When
two sources differ, one value stays in the field and ``conflicts`` names
each value with its source. A record with the name of the row wins over one that
came through a synonym. For ``withdrawn`` and ``black_box_warning`` a
warning wins over its absence, and false needs a source that states it.

A product or a label with several substances stands in ``combinations`` of each
of them, and gives no other field. ``incomplete_sources`` of each row, and the
manifest beside the output, name the harvests that are absent, cut, damaged or
without a checkpoint.
A file of another package that is absent does not count: the manifest and the
log name it.

Usage:
    python -m pysubstance.unified [--output DIR] [--input DIR]
"""

import argparse
import json
import os
import re
import sys
import unicodedata
from functools import lru_cache
from pathlib import Path
from typing import Optional


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def normalize(s: str) -> str:
    """Lightweight normalisation: strip whitespace + lowercase."""
    if not s:
        return ""
    return s.strip().lower()


def _fault(name: str, cache_dir: Path) -> Optional[str]:
    """Why the file of harvest ``name`` is not known to be whole, or None.

    The checkpoint must be of this dataset, be at its end, record no loss, and
    record the size of the file, no more bytes than the file has, and every row
    as ``added``. A file of
    :data:`OPTIONAL_SOURCES` may have no checkpoint.
    """
    path = cache_dir / f"{name}_checkpoint.json"
    if not path.exists():
        return None if name in OPTIONAL_SOURCES else "no_checkpoint"
    try:
        checkpoint = json.loads(path.read_text(encoding="utf-8"))
        if checkpoint.get("dataset", name) != name:
            return "no_checkpoint"
        if checkpoint.get("cursor", 0) is not None:
            return "cut"
        if "failed" in checkpoint:
            return "failed"
        if checkpoint.keys() & {"lost", "cut"}:
            return "lost"
        # harvestkit 0.1.5a1 or older recorded no count of added rows.
        if "size" not in checkpoint or checkpoint.get("added", 0) < checkpoint.get("total", 0):
            return "old_checkpoint"
        return None if (cache_dir / f"{name}.jsonl").stat().st_size >= checkpoint["size"] else "cut"
    except (ValueError, AttributeError, TypeError):  # not the JSON of a checkpoint
        return "cut"


def load_jsonl(name: str, cache_dir: Path, damaged: Optional[dict] = None):
    """Yield dicts from {cache_dir}/{name}.jsonl, without the lines that are not whole JSON.

    A byte that is not UTF-8 is replaced. ``damaged`` gets the count of both.
    """
    path = cache_dir / f"{name}.jsonl"
    if not path.exists():
        print(f"  [WARN] {path} not found — skipping", file=sys.stderr)
        return
    skipped = replaced = 0
    with open(path, "rb") as fh:
        for i, raw in enumerate(fh):
            try:
                line = raw.decode("utf-8")
            except UnicodeDecodeError:
                line = raw.decode("utf-8", errors="replace")
                replaced += 1
            line = line.strip()
            if not line:
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                row = None
            if isinstance(row, dict):
                yield row
            else:
                skipped += 1
            if i % 10_000 == 0 and i:
                print(f"    … {name}: {i:,} rows read", flush=True)
    if skipped or replaced:
        print(f"  [WARN] {path}: {skipped} lines skipped, not whole JSON; "
              f"{replaced} lines with bytes that are not UTF-8", file=sys.stderr)
        if damaged is not None:
            damaged[name] = {"skipped_lines": skipped, "lines_with_replaced_bytes": replaced}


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
        "chembl_flags": None,
        "usan_stem": None,
        "molecular_formula": None,
        "smiles": None,
        "inchi": None,
        "synonyms": [],
        "brand_names": [],
        "country_ids": {},
        "country_status": {},
        "combinations": [],
        "ipa": {},
        "arpabet": None,
        "synonym_pronunciations": {},
        "categories": [],
        "tripsit_summary": None,
        "conflicts": {},
        "_origin": {},
        "_synonym": set(),  # the fields that a record under a synonym filled
    }


#: A warning of one source is never hidden by another source.
_WARNINGS = ("withdrawn", "black_box_warning")


def _flag(value):
    """True or None. ChEMBL documents 0 as the default value of its flags, so 0
    does not say that there is no warning."""
    return True if value == 1 else None


def _conflict(entry: dict, field: str, value, source: str, **more):
    found = entry["conflicts"].setdefault(field, [])
    item = {"source": source, "value": value, **more}
    if item not in found:
        found.append(item)


def _is_own(entry: dict, name: str) -> bool:
    """Whether ``name`` is the name of the row, not a synonym of it."""
    return normalize(entry["inn"]) == normalize(name)


def _claim(entry: dict, field: str, value, source: str, fill: bool = True, own: bool = True):
    """Set ``field`` when it is empty, and keep a different value visible.

    A value of a record with the name of the row (``own``) replaces one that came
    through a synonym. With ``fill=False`` the value only stays visible.
    """
    if value is None or value == "":
        return
    held = entry[field]
    if held == value:
        if own and fill:
            entry["_synonym"].discard(field)
        return
    empty = held is None or held == ""
    if not empty:
        _conflict(entry, field, held, entry["_origin"][field])
    if not empty or not fill:
        _conflict(entry, field, value, source)
    if (fill and (empty or own and field in entry["_synonym"])) or (field in _WARNINGS and value is True):
        entry[field] = value
        entry["_origin"][field] = source
        if own:
            entry["_synonym"].discard(field)
        else:
            entry["_synonym"].add(field)


def _claim_atc(entry: dict, codes, source: str, own: bool = True, add: bool = False):
    """Set the ATC codes when there are none, and keep other codes visible.

    Codes under the name of the row replace those that came through a synonym.
    With ``add``, codes that came in the same way are added.
    """
    if not codes:
        return
    held, by_synonym = entry["atc_codes"], "atc_codes" in entry["_synonym"]
    if not held or own and by_synonym:
        entry["atc_codes"] = list(codes)
        for code in held:
            _conflict(entry, "atc_codes", code, entry["_origin"]["atc_codes"])
        entry["_origin"]["atc_codes"] = source
        if own:
            entry["_synonym"].discard("atc_codes")
        else:
            entry["_synonym"].add("atc_codes")
    elif add and own != by_synonym:
        held += [c for c in codes if c not in held]
    else:
        for code in codes:
            if code not in held:
                _conflict(entry, "atc_codes", code, source)


def _index_alias(canonical: dict, shared: dict, entry: dict, alias: str, source: str, first_wins: bool = False):
    """Let ``alias`` find ``entry``. An alias of two substances finds neither, or
    with ``first_wins`` the first one."""
    key = normalize(alias)
    if not key:
        return
    holders = shared.get(key, [])
    owner = canonical.get(key) or (holders[0] if holders else None)
    if owner is None:
        canonical[key] = entry
    elif owner is not entry:
        _conflict(entry, "synonyms", alias, source, shared_with=owner["inn"])
        shared[key] = holders + [e for e in (owner, entry) if not any(e is h for h in holders)]
        if normalize(owner["inn"]) != key:
            _conflict(owner, "synonyms", alias, source, shared_with=entry["inn"])
            if first_wins:
                canonical.setdefault(key, entry)
            else:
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


#: What stands between the substances in the name of a combination.
_NAME_SEPARATORS = r";|/|\+|,|\band\b|\bwith\b"
#: Words of a salt or a hydrate.
_SALT_WORDS = frozenset("""
    acetate aluminum aluminium ammonium anhydrous arginine aspartate axetil benzathine besilate besylate bitartrate
    bromide calcium camsylate carbonate chloride citrate dihydrate dihydrochloride diphosphate disodium edisylate
    esylate ethanolate fumarate gluconate glucuronate hcl hemifumarate hemihydrate hemisulfate hydrate hydrobromide
    hydrochloride hyclate hydroiodide iodide lactate lysine magnesium malate maleate meglumine mesilate mesylate
    monohydrate monohydrochloride monosodium napsylate nitrate oxalate pamoate pentahydrate phosphate potassium
    saccharate salicylate sesquihydrate sodium stearate succinate sulfate sulphate tannate tartrate terephthalate
    tetrahydrate tosylate trihydrate trisodium tromethamine zinc
""".split())
#: Words of a dosage form, a route or a release.
_FORM_WORDS = frozenset("""
    acting aerosol buccal capsule capsules chewable coated concentrate controlled cream delayed delayed-release
    disintegrating dr effervescent elixir emulsion enteric er extended extended-release external film film-coated foam
    for gel im immediate inhalation injectable injection ir iv kit long long-acting lotion lozenge metered modified
    nasal ointment ophthalmic oral orally otic patch pellets powder prolonged rectal release solution spray sr
    sterile sublingual suppository suspension sustained syrup system tablet tablets topical transdermal usp vaginal xl xr
""".split())


def _words(name: str) -> list:
    return re.findall(r"[^\s(),]+", normalize(name))


def _base(name: str) -> str:
    """The name without its salt and form words, or "" when no other word stays."""
    return " ".join(w for w in _words(name) if w not in _SALT_WORDS and w not in _FORM_WORDS)


def _parts(name: str, separators: str) -> list:
    """The substances in ``name``. A salt or form alone is not a substance.

    Two salts of one substance are one part.
    """
    parts = {}
    for part in re.split(separators, name, flags=re.IGNORECASE):
        if _words(part) and set(_words(part)) - _FORM_WORDS:
            parts.setdefault(_base(part) or normalize(part), part.strip())
    return list(parts.values())


def _combine(canonical: dict, names: list, item: dict) -> bool:
    """List ``item`` as a combination at each substance of ``names`` that has a row."""
    entries = [canonical.get(normalize(n)) or canonical.get(_base(n)) for n in names]
    for entry in {id(e): e for e in entries if e is not None}.values():
        found = {k: v for k, v in item.items() if v}
        found["substances"] = names
        if found not in entry["combinations"]:
            entry["combinations"].append(found)
    return any(e is not None for e in entries)


def _add_product(canonical: dict, name: str, source: str, country: str, separators: str = r";|\+",
                 brand: str = "", id_val: str = "", status: str = "") -> bool:
    """Add a product to the row of its substance, or as a combination to several.

    Returns whether ``name`` has a row.
    """
    parts = _parts(name, separators)
    if len(parts) > 1:
        # A combination can have a row of its own, for example an ATC term.
        names = [name]
        _combine(canonical, parts, {"source": source, "country": country, "brand": brand, "id": id_val,
                                    "status": status})
    else:
        names = [name, *re.split(separators, name, flags=re.IGNORECASE)]
    entry = next((canonical[k] for k in map(normalize, names) if k in canonical), None)
    if entry is None:
        return False
    _add_brand(entry, brand)
    _add_country_id(entry, country, id_val, status)
    return True


_COMBINATION = re.compile(r"/|\+|\band\b|\bwith\b|\bcombinations?\b", re.IGNORECASE)
#: Spellings that differ between Dutch and English: fenytoïne, phenytoin. An "h" that starts "hydro" stays: it can
#: be that of the salt, as in METHYLFENIDAATHYDROCHLORIDE.
_SPELLINGS = tuple((re.compile(given), common) for given, common in (
    (r"([rtc])h(?!ydr|emi)", r"\1"), ("ph(?!ydr|emi)", "f"), ("ae|oe", "e"), ("[yj]", "i"), ("c", "k"), ("z", "s"),
    ("natrium", "sodium"), ("kalium", "potassium"), ("waterstof", "hidrogen"),
    ("propaandiol", "propanediol"), ("iet$", "ite"), (r"([aeiou])\1+", r"\1")))
#: More salts, esters and solvents that the Dutch list adds to a name.
_DUTCH_SALT_WORDS = _SALT_WORDS | frozenset("""
    acetonide acetonsolvate anhydride benzoate butanol butylamine choline cilexetil citroenzuur cyclamate
    cyclotate decanoate diacetate diadipate diaspartate dibesilate dibromide dichloride diethylamine
    diisethionate difumarate digluconate dihydrobromide dihydrogen dimaleate dimeglumine dimesilate dimethylsulfoxide dinitrate dipalmitate dipotassium
    dipropionate ditartrate ditosilate embonate enantate epolamine ethylsuccinate etiprate furoate hemi hemisuccinate
    hemitartrate hexacetonide hippurate hydrogen isetionate lactobionate methylsulfate monofumarate mononitrate
    monopotassium olamine palmitate pamoatinezuur pentahydrochloride pivalate propanediol propanolsolvate
    propionate propyleneglycolate pyroglutaminezuur resinate solvate tert tetrahydrochloride tetrasodium
    trifenatate trifluoracetate trometamol undecanoate valerate xinafoate
""".split())


def _letters(word: str) -> str:
    """A word in one spelling for Dutch and English. One with a digit and a roman number stay as they are."""
    if not re.search(r"\d|^[ivx]+[a-z]?$", word):
        for given, common in _SPELLINGS:
            word = given.sub(common, word)
    return word


_SALT = "|".join(sorted({_letters(w).removesuffix("e") for w in _DUTCH_SALT_WORDS}, key=len, reverse=True))
_SALTS = re.compile(f"(({_SALT})e?)*")
_ACID = re.compile("(ium|ine?)?sur|at|ikakid")
#: The "e" at the end of a word or before its salts: amlodipine, AMLODIPINEBESILAAT. Any other "e" counts, as in
#: maleate and malate.
_LAST_E = re.compile(f"(?<=.)e(?=(({_SALT})e?)*$)")


@lru_cache(maxsize=None)
def _spelling(name: str) -> str:
    """``name`` in one spelling for Dutch and English, without spaces."""
    plain = "".join(c for c in unicodedata.normalize("NFKD", name.lower()) if not unicodedata.combining(c))
    return "".join(_LAST_E.sub("", _letters(word)) for word in re.findall(r"[a-z0-9]+", plain))


#: Water of crystallisation, the number of a food additive, a proportion or form of the salt, the size of a macrogol:
#: "2,5-WATER", "(E 330)", "0,5-SULFAAT", "(S)-MALAAT", "(4:3)", "MACROGOL 4000".
_NOT_NAME = re.compile(
    r"\b[\dnx]+([.,/]\d+)?- ?water\b|\(e \d+\w?( \(i+\))?\)|\(\d:\d\)|(?<=macrogol )\d+"
    r"|\b(watervrij|gehydrateerd|vloeibaar|synthetisch)\b"
    r"|(?<=[ -])(\d+([.,]\d+)?|x|\(?[srdl](,l)?\)?)-(?=[a-z]{4})", re.IGNORECASE)


def _salts(name: str) -> set:
    """The salts in an English name. Its water does not count."""
    return {_spelling(w) for w in _words(name)
            if w in _DUTCH_SALT_WORDS and w != "anhydrous" and not w.endswith("hydrate")}


def _salts_added(dutch: str, name: str) -> Optional[set]:
    """The salts of a Dutch substance that is the substance of an English ATC name, or None when it is another one.

    A registry also gives the code of a relative: diamorfine has that of morphine,
    and mycofenolaatmofetil that of the acid. So only salts can stand around the
    name, and each salt of the ATC name must be there.
    """
    english, acid = re.subn(r"ic acid\b", "", name, flags=re.IGNORECASE)
    core = "".join(_spelling(w) for w in _words(english) if w not in _DUTCH_SALT_WORDS)
    dutch = _spelling(_NOT_NAME.sub(" ", dutch))
    before, found, after = dutch.partition(core) if core else ("", "", dutch)
    if acid:
        ending = _ACID.match(after)
        found, after = found and ending, after[ending.end():] if ending else after
    if core and not found or not _SALTS.fullmatch(before) or not _SALTS.fullmatch(after):
        return None
    there = {m[0] for text in (before, after) for m in re.finditer(_SALT, text)}
    needed = _salts(english)
    return there if needed <= there and (core or needed == there) else None


def _by_spelling(canonical: dict) -> dict:
    """The row of each spelling that only one row has."""
    found: dict = {}
    for key, entry in canonical.items():
        found[_spelling(key)] = entry if found.get(_spelling(key), entry) is entry else None
    return found


def _entry_of_atc(canonical: dict, atc_to_entries: dict, field: str, substances: list) -> Optional[dict]:
    """The one row that a Dutch ATC field names, for example "L01BA04 - Pemetrexed".

    The row must have the code and the name, and the name must be that of the
    substance. A code can be of a group: all the epoetins have B03XA01, and
    ChEMBL has it at one of them only.
    """
    combination = len(substances) > 1
    found = {}
    for item in field.split("#"):
        code, _, name = item.strip().partition(" - ")
        # The code of a combination can also stand at one of its substances.
        holders = [e for e in atc_to_entries.get(code.strip(), [])
                   if (len(_parts(e["inn"], _NAME_SEPARATORS)) > 1 if combination
                       else not _COMBINATION.search(e["inn"]))]
        if name:
            first = _parts(name, _NAME_SEPARATORS)[:1] if combination else [name]
            salts = [added for s in substances for n in first if (added := _salts_added(s, n)) is not None]
            if not salts:
                continue
            named = canonical.get(normalize(name))
            holders = [e for e in holders if (e is named if named is not None
                                              else _base(name) and _base(e["inn"]) == _base(name))]
            if not combination:  # a row of another salt is not that of the product
                holders = [e for e in holders if _salts(e["inn"]) <= salts[0]]
        if len(holders) == 1:
            found[id(holders[0])] = holders[0]
    return next(iter(found.values())) if len(found) == 1 else None


#: Latin forms: natrii, natricum, oxycodoni, dimethylis, acetas, ibuprofenum. "ADNr" is recombinant.
_LATIN = tuple((re.compile(latin), common) for latin, common in (
    (r"\b(\w*hydric(um|us)|adnr)\b", ""), (r"(natri|kali|calci|magnesi)c(um|us)\b", r"\1um"), (r"ii\b", "ium"),
    (r"(?<=[a-z]{3})i\b|(?<=yl)is\b", ""), (r"(?<=..)as\b", "ate"), (r"(?<=..[^i\W])um\b", ""),
    ("hydrogeno", "hydrogen "), ("troph", "trop")))
#: The Latin name of mesna and of insulin lispro ends in "-um".
_LAST_VOWEL = re.compile(r"(?<=\w{3})[ao]\b", re.IGNORECASE)


@lru_cache(maxsize=None)
def _from_latin(name: str) -> str:
    """A Latin substance near its English name: "oxycodon hydrochlorid" for oxycodoni hydrochloridum."""
    name = re.sub(r"\bacidum (\w+ic)um\b", r"\1 acid", name.lower())
    for latin, common in _LATIN:
        name = latin.sub(common, name)
    return name


def _entry_of_latin(by_spelling: dict, atc_to_entries: dict, code: str, substances: list) -> Optional[dict]:
    """The one row of a product with Latin substances and an ATC code without a name.

    It is the row with the name of the substance, or else the row that has the
    code and the name without its salt. When the code stands at another
    substance only, the name or the code is wrong: lisdexamfetamine products
    are in the list as dexamfetaminum.
    """
    names = [_from_latin(s) for s in substances]
    if not names:
        return None
    combination = len(names) > 1
    code = code.strip()
    with_code = atc_to_entries.get(code, [])
    # The code of a combination can also stand at one of its substances.
    holders = [e for e in with_code if bool(_COMBINATION.search(e["inn"])) == combination]
    if combination:
        holders = [e for e in holders
                   if any(_salts_added(n, _parts(e["inn"], _NAME_SEPARATORS)[0]) is not None for n in names)]
    else:
        name = _LAST_VOWEL.sub("", names[0])
        spelling = _spelling(names[0])
        same = by_spelling.get(spelling)
        if (len(holders) < len(with_code)  # one line of a combination product
                or same and not _salts(same["inn"]) <= {m[0] for m in re.finditer(_SALT, spelling)}):
            same = None
        holders = [e for e in holders if any((salts := _salts_added(name, _LAST_VOWEL.sub("", n))) is not None
                                             and _salts(e["inn"]) <= salts for n in [e["inn"], *e["synonyms"]])]
        # The list has old codes, that no row has: everolimus with L01XE10, not L01EG02.
        old = not with_code and same and (
            not same["atc_codes"] or any(c.startswith(code[:3]) for c in same["atc_codes"]))
        if same and (same in with_code or holders or old):
            return same
    if len(holders) > 1:  # a salt and its substance
        holders = [e for e in holders if not _salts(e["inn"])]
    return holders[0] if len(holders) == 1 else None


# ---------------------------------------------------------------------------
# Boxed warnings of labels
# ---------------------------------------------------------------------------

class _Warnings:
    """Joins the labels to the rows, to tell which substance has a boxed warning.

    A label is certain for the substance that it names and for that name without
    salt and form words. It is not certain for another salt, or for a substance
    whose name is a part of the name on the label, or for the substances that
    share the name as a synonym.

    Most labels with a warning have no name field, only a text with the active
    and the inactive ingredients. It is not certain for each substance in it.
    """
    MAX_LABELS = 10  # some 15,000 labels list magnesium stearate

    def __init__(self, canonical: dict, shared: dict, uniis: dict):
        self.canonical = canonical
        self.shared = shared  # alias of two or more substances -> their entries
        self.uniis = uniis  # UNII -> name
        self.bases: dict[str, list] = {}
        for key, entry in canonical.items():
            self.bases.setdefault(_base(key), []).append(entry)
        self.certain: set[int] = set()  # id of an entry
        self.doubtful: dict[int, dict] = {}  # id of an entry -> name on the label -> labels
        self.clear: set[int] = set()  # id of an entry with a certain label without a warning
        self.combined: set[int] = set()  # id of an entry in a combination with a warning
        self.salts: dict[str, set] = {}  # "sodium", also a part of other names -> id of its rows
        self.entries = {id(e): e for e in canonical.values()}
        self.listed: dict[int, dict] = {}  # id of an entry -> name in a list of ingredients -> labels
        self.phrases: dict[str, dict] = {}  # first word -> words of a name -> id of its rows
        # Another salt of a listed substance is in doubt too. "Ferric" of ferric citrate is no substance.
        others = {name: self.bases[name] for name in self.bases.keys() & (canonical.keys() | shared.keys())}
        for names in ({k: [e] for k, e in canonical.items()}, shared, others):
            for name, entries in names.items():
                words = tuple(_words(name))
                if _base(name) or len(set(words) - _FORM_WORDS) > 1:
                    self.phrases.setdefault(words[0], {}).setdefault(words, set()).update(map(id, entries))
                elif words and words[0] in _SALT_WORDS:
                    self.salts.setdefault(words[0], set()).update(map(id, entries))
        self.joined: dict[str, tuple] = {}  # name -> its rows, because many labels have one name
        self.nameless = 0
        self.unknown = 0

    def add(self, label: dict):
        """Take one label, with or without a boxed warning."""
        boxed = bool(label.get("boxed_warning"))
        listed = label.get("substance_name") or []
        uniis = label.get("unii") or []
        by_unii = [self.uniis[u] for u in uniis if u in self.uniis]
        if not listed and len(by_unii) == len(uniis):
            listed = by_unii
        generic = _parts(label.get("generic_name") or "", _NAME_SEPARATORS)
        names = _parts(";".join(listed), ";") or generic
        if not names:
            if boxed:
                self._add_ingredients(label.get("spl_product_data_elements") or "", label.get("set_id"))
            return
        if len(names) > 1:
            if not boxed:
                return
            known = _combine(self.canonical, names, {
                "source": "openfda_labels", "country": "US", "brand": label.get("brand_name"),
                "id": label.get("set_id"), "boxed_warning": True})
            self.unknown += not known
            for name in names:
                self.combined.update(*self._join(name))
            return
        certain, doubtful = set(), set()
        for name in [*listed, *by_unii] or names:
            sure, unsure = self._join(name)
            certain |= sure
            doubtful |= unsure
        # When the fields of a label name different substances, no join is certain.
        if len(generic) > 1 or len(uniis) > max(len(listed), 1):
            certain, doubtful = set(), doubtful | certain
        for name in generic:
            sure, unsure = self._join(name)
            doubtful |= sure | unsure
        if not boxed:
            if "boxed_warning" in label:
                self.clear |= certain
            return
        self.certain |= certain
        for number in doubtful - self.certain:
            self.doubtful.setdefault(number, {}).setdefault(names[0], []).append(label.get("set_id"))
        self.unknown += not (certain or doubtful)

    def _add_ingredients(self, text: str, number):
        """Take the ingredients of a label with a warning and without a name field."""
        words = _words(text)
        found = {}
        for start, word in enumerate(words):
            for phrase, entries in self.phrases.get(word, {}).items():
                if tuple(words[start:start + len(phrase)]) == phrase:
                    for entry in entries:
                        found.setdefault(entry, " ".join(phrase))
        for word in self.salts.keys() & set(words):  # not false, but no conflict: it can be another substance
            self.combined |= self.salts[word]
        for entry, name in found.items():
            labels = self.listed.setdefault(entry, {}).setdefault(name, [])
            if len(labels) < self.MAX_LABELS:
                labels.append(number)
        self.nameless += not words
        self.unknown += bool(words) and not found

    def _join(self, name: str):
        """The rows that ``name`` surely is, and those that it can be."""
        if name in self.joined:
            return self.joined[name]
        base = _base(name)
        certain = {id(self.canonical[k]) for k in (normalize(name), base) if k and k in self.canonical}
        doubtful = {id(e) for e in self.bases.get(base, []) if base}
        doubtful |= {id(e) for k in (normalize(name), base) for e in self.shared.get(k, [])}
        words = _words(name)
        for start in range(len(words)):
            for end in range(start + 1, len(words) + 1):
                part = " ".join(words[start:end])
                if _base(part) and part in self.canonical:
                    doubtful.add(id(self.canonical[part]))
        self.joined[name] = certain, doubtful - certain
        return self.joined[name]

    def settle(self, complete: bool):
        """Set the flag of each row, after the last label.

        Only a harvest that is known to be complete can say that no label has
        a warning. A warning of ChEMBL on one form of a substance puts the other
        forms in doubt.
        """
        warned = [(base, entry) for base, entries in self.bases.items() if base for entry in entries
                  if entry["black_box_warning"] is True]
        for number in self.certain:
            _claim(self.entries[number], "black_box_warning", True, "openfda_labels")
        for doubts in (self.doubtful, self.listed):
            for number, labels in doubts.items():
                entry = self.entries[number]
                if entry["black_box_warning"] is True:
                    continue
                for name, ids in labels.items():
                    _conflict(entry, "black_box_warning", True, "openfda_labels", name=name, labels=ids)
        of_a_form = set()
        for base, giver in warned:
            for entry in self.bases[base]:
                if entry["black_box_warning"] is not True:
                    of_a_form.add(id(entry))
                    _conflict(entry, "black_box_warning", True, "chembl_drugs", name=giver["inn"])
        if complete:
            for number in (self.clear - self.certain - self.doubtful.keys() - self.listed.keys() - self.combined
                           - of_a_form):
                _claim(self.entries[number], "black_box_warning", False, "openfda_labels")


#: Every harvest that the build reads.
SOURCES = (
    "chembl_drugs", "rxnorm_drugs", "who_atc", "kegg_drugs", "ema_epar", "fda_ndc",
    "fda_orange_book", "ansm_drugs", "aemps_drugs", "anvisa_drugs", "titck_drugs",
    "swissmedic_drugs", "cbg_drugs", "pharmac_drugs", "pmda_drugs", "anmat_drugs",
    "grls_drugs", "openfda_labels", "tripsit_drugs", "erowid_substances",
    "wiktionary_pronunciations", "cmu_pronunciations",
    "drugbank_open", "who_inn",
)

#: Files of :data:`SOURCES` that this package does not harvest.
OPTIONAL_SOURCES = ("tripsit_drugs", "erowid_substances", "wiktionary_pronunciations", "cmu_pronunciations")

#: Why a source is incomplete, in the words of the manifests of harvestkit.
_REASONS = {"absent": "not started", "cut": "stopped", "damaged": "damaged",
            "no_checkpoint": "no checkpoint", "old_checkpoint": "old checkpoint",
            "failed": "failed items", "lost": "lost rows"}
_FAULT_TEXTS = {"no_checkpoint": "no checkpoint, so the file may hold only a part",
               "old_checkpoint": "the checkpoint does not record every row, so rows may be missing "
                                 "(harvestkit 0.1.5a1 or older, a killed run, or a checkpoint that was moved "
                                 "away or damaged); harvest it again with --refresh"}


def _write(path: Path, text_lines):
    """Replace ``path`` in one step, so a killed run leaves the earlier file."""
    part = path.with_name(path.name + ".tmp")
    with open(part, "w", encoding="utf-8") as fh:
        fh.writelines(text_lines)
    os.replace(part, path)


def _write_manifests(output_dir: Path, manifest: dict):
    # The second name is that of earlier versions, for the programs that read it.
    for name in ("unified_drugs_manifest.json", "unified_drugs.manifest.json"):
        _write(output_dir / name, [json.dumps(manifest, indent=2) + "\n"])


# ---------------------------------------------------------------------------
# Main build
# ---------------------------------------------------------------------------

def build(cache_dir: Path, output_dir: Path):
    """Fold the harvests in ``cache_dir`` into ``unified_drugs.jsonl`` and its manifest.

    A harvest that is absent or not known to be whole stands in
    ``incomplete_sources``; one with a file also gives a warning. A file of
    :data:`OPTIONAL_SOURCES` that is absent does not: the manifest and the log
    name it.
    """
    incomplete = {}
    losses = {}  # source → "failed" or "lost"; the rows say "cut" for both
    missing_optional = []
    for name in SOURCES:
        if not (cache_dir / f"{name}.jsonl").exists():
            if name in OPTIONAL_SOURCES:
                missing_optional.append(name)
                print(f"  [INFO] {name}: no file, and this package does not harvest it")
            else:
                incomplete[name] = "absent"
        elif fault := _fault(name, cache_dir):
            incomplete[name] = fault
            if fault in ("failed", "lost"):
                incomplete[name], losses[name] = "cut", fault
            print(f"  [WARN] {name}: {_FAULT_TEXTS.get(fault, 'the harvest did not reach its end or lost rows, only a part is used')}",
                  file=sys.stderr)
    damaged: dict[str, dict] = {}  # source → counts of its damaged lines

    canonical: dict[str, dict] = {}  # normalized_name → entry dict
    shared: dict[str, list] = {}  # alias of two or more substances → their entries

    # ------------------------------------------------------------------
    # Step 1: ChEMBL anchor
    # ------------------------------------------------------------------
    print("Step 1: Loading ChEMBL …")
    molecules: dict[str, list] = {}  # normalized_name → rows
    for row in load_jsonl("chembl_drugs", cache_dir, damaged):
        if row.get("pref_name"):
            molecules.setdefault(normalize(row["pref_name"]), []).append(row)
    for key, rows in molecules.items():
        last = rows[-1]  # of the molecules with one name, the last one fills the row
        entry = canonical[key] = _empty_entry(last["pref_name"])
        entry["chembl_flags"] = {f: last.get(f) for f in ("withdrawn_flag", "black_box_warning")}
        for row in reversed(rows):
            for field, value in {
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
            }.items():
                _claim(entry, field, value, "chembl_drugs", fill=row is last)
            _claim_atc(entry, row.get("atc_classifications") or [], "chembl_drugs")
            for syn in row.get("synonyms") or []:
                name = isinstance(syn, dict) and (syn.get("name") or syn.get("molecule_synonym"))
                if name and name not in entry["synonyms"]:
                    entry["synonyms"].append(name)
    # After all the preferred names, because a name wins over a synonym.
    for entry in list(canonical.values()):
        for syn in entry["synonyms"]:
            _index_alias(canonical, shared, entry, syn, "chembl_drugs")

    print(f"  ChEMBL anchor: {len(set(id(v) for v in canonical.values())):,} unique entries")

    # ------------------------------------------------------------------
    # Step 2: RxNorm (IN / PIN only)
    # ------------------------------------------------------------------
    print("Step 2: Loading RxNorm …")
    for row in load_jsonl("rxnorm_drugs", cache_dir, damaged):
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
        own = _is_own(e, name)
        _claim(e, "rxcui", row.get("rxcui"), "rxnorm_drugs", own=own)
        _claim_atc(e, row.get("atc_codes"), "rxnorm_drugs", own=own)

    print(f"  After RxNorm: {len(set(id(v) for v in canonical.values())):,} unique entries")

    # ------------------------------------------------------------------
    # Step 3: WHO ATC (5th-level only = single substance)
    # ------------------------------------------------------------------
    print("Step 3: Loading WHO ATC …")
    for row in load_jsonl("who_atc", cache_dir, damaged):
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
            canonical[key] = _empty_entry(name)
        e = canonical[key]
        own = _is_own(e, name)
        _claim_atc(e, [atc_code], "who_atc", own=own, add=True)
        # The hierarchy is that of the first code; the next codes give no conflict.
        if not e["atc_hierarchy"] or own == ("atc_hierarchy" in e["_synonym"]):
            _claim(e, "atc_hierarchy", hierarchy, "who_atc", own=own)

    print(f"  After WHO ATC: {len(set(id(v) for v in canonical.values())):,} unique entries")

    # ------------------------------------------------------------------
    # Step 4: KEGG IDs
    # ------------------------------------------------------------------
    print("Step 4: Loading KEGG …")
    for row in load_jsonl("kegg_drugs", cache_dir, damaged):
        names = [n for n in row.get("names", []) if normalize(n) in canonical]
        if not names:
            continue
        name = next((n for n in names if _is_own(canonical[normalize(n)], n)), names[0])
        e = canonical[normalize(name)]
        own, number, formula = _is_own(e, name), row.get("kegg_id") or None, row.get("formula")
        before, earlier = e["kegg_id"], e["molecular_formula"]
        _claim(e, "kegg_id", number, "kegg_drugs", own=own)
        # The identifier and the formula are of one record.
        if e["kegg_id"] != number:
            _claim(e, "molecular_formula", formula, "kegg_drugs", fill=False)
        elif before == number:
            _claim(e, "molecular_formula", formula, "kegg_drugs", own=own)
        else:
            e["molecular_formula"] = None
            _claim(e, "molecular_formula", formula, "kegg_drugs", own=own)
            _claim(e, "molecular_formula", earlier, "kegg_drugs", fill=False)

    # ------------------------------------------------------------------
    # Step 5: EMA EPAR
    # ------------------------------------------------------------------
    print("Step 5: Loading EMA EPAR …")
    for row in load_jsonl("ema_epar", cache_dir, damaged):
        inn = (row.get("inn_common_name") or row.get("active_substance") or "").strip()
        if not inn:
            continue
        key = normalize(inn)
        number, status = str(row.get("product_number") or ""), row.get("authorisation_status") or ""
        parts = _parts(inn, r";|/|,|\band\b")
        if len(parts) > 1:
            _combine(canonical, parts, {"source": "ema_epar", "country": "EU", "brand": row.get("medicine_name"),
                                        "id": number, "status": status})
        if key not in canonical:
            canonical[key] = _empty_entry(inn)
        e = canonical[key]
        if row.get("atc_code"):
            _claim_atc(e, [row["atc_code"]], "ema_epar", own=_is_own(e, inn))
        _add_country_id(e, "EU", number, status)

    print(f"  After EMA EPAR: {len(set(id(v) for v in canonical.values())):,} unique entries")

    # ------------------------------------------------------------------
    # Step 6: Country datasets → brand names + registration IDs
    # ------------------------------------------------------------------
    print("Step 6: Country registration datasets …")

    # --- USA: FDA NDC ---
    print("  fda_ndc …")
    for row in load_jsonl("fda_ndc", cache_dir, damaged):
        _add_product(canonical, row.get("substance_name") or row.get("generic_name") or "", "fda_ndc", "US",
                     brand=(row.get("brand_name") or "").strip(), id_val=row.get("product_ndc"))

    # --- USA: FDA Orange Book ---
    print("  fda_orange_book …")
    for row in load_jsonl("fda_orange_book", cache_dir, damaged):
        _add_product(canonical, row.get("ingredient") or "", "fda_orange_book", "US",
                     brand=(row.get("trade_name") or "").strip(), id_val=row.get("appl_no"),
                     status=row.get("drug_type") or "")

    # --- France: ANSM ---
    print("  ansm_drugs …")
    for row in load_jsonl("ansm_drugs", cache_dir, damaged):
        # A salt and its active part have one link number: they are one substance.
        # Older harvests have no link, so there the names with a row count.
        linked: dict = {}
        for number, sub in enumerate(row.get("substances") or []):
            if not isinstance(sub, dict):
                sub = {"name": str(sub)}
            linked.setdefault(sub.get("link") or -number, []).append(sub.get("name") or "")
        names = [next((n for n in found if normalize(n) in canonical), found[0]) for found in linked.values()]
        if not any(isinstance(sub, dict) and "link" in sub for sub in row.get("substances") or []):
            names = [n for n in names if normalize(n) in canonical] or names
        _add_product(canonical, ";".join(names), "ansm_drugs", "FR", separators=";",
                     brand=(row.get("specialite_name") or "").strip(), id_val=str(row.get("cis_code") or ""),
                     status=row.get("status") or "")

    # --- Spain: AEMPS ---
    print("  aemps_drugs …")
    for row in load_jsonl("aemps_drugs", cache_dir, damaged):
        _add_product(canonical, row.get("vtm") or "", "aemps_drugs", "ES",
                     brand=(row.get("nombre") or "").strip(), id_val=str(row.get("nregistro") or ""))

    # --- Brazil: ANVISA ---
    print("  anvisa_drugs …")
    for row in load_jsonl("anvisa_drugs", cache_dir, damaged):
        _add_product(canonical, row.get("principio_ativo") or "", "anvisa_drugs", "BR", separators=r";|\+|,",
                     brand=(row.get("nome_produto") or "").strip(), id_val=str(row.get("numero_registro") or ""),
                     status=row.get("situacao") or "")

    # --- Turkey: TITCK ---
    print("  titck_drugs …")
    for row in load_jsonl("titck_drugs", cache_dir, damaged):
        _add_product(canonical, row.get("atc_adi") or "", "titck_drugs", "TR", separators=r";|\+|,|\band\b",
                     brand=(row.get("ilac_adi") or "").strip(), id_val=str(row.get("barkod") or ""))

    # --- Switzerland: Swissmedic (match by ATC) ---
    print("  swissmedic_drugs …")
    # ATC → entry index, also for the Netherlands
    atc_to_entries: dict[str, list] = {}
    for e in {id(v): v for v in canonical.values()}.values():
        for atc in e.get("atc_codes", []):
            atc_to_entries.setdefault(atc, []).append(e)
    by_spelling = _by_spelling(canonical)
    for row in load_jsonl("swissmedic_drugs", cache_dir, damaged):
        # Harvests of the shorter list have no ATC code.
        entry = _entry_of_latin(by_spelling, atc_to_entries, row.get("atc_code") or "",
                                _parts(row.get("wirkstoffe") or "", ","))
        if entry is not None:
            _add_brand(entry, (row.get("bezeichnung") or "").strip())
            _add_country_id(entry, "CH", str(row.get("zulassungsnummer") or ""))

    # --- Netherlands: CBG ---
    print("  cbg_drugs …")
    for row in load_jsonl("cbg_drugs", cache_dir, damaged):
        substances = row.get("werkzamestoffen") or ""
        if isinstance(substances, list):
            substances = "#".join(map(str, substances))
        brand = (row.get("productnaam") or "").strip()
        reg = str(row.get("registratienummer") or "")
        if not _add_product(canonical, substances, "cbg_drugs", "NL", separators="#", brand=brand, id_val=reg):
            parts = _parts(substances, "#")
            atc = row.get("atc") or ""
            entry = None
            # A line of a combination product can have one of its substances only.
            if len(parts) == 1 and not _COMBINATION.search(atc):
                entry = by_spelling.get(_spelling(_NOT_NAME.sub(" ", parts[0])))
            if entry is None:
                entry = _entry_of_atc(canonical, atc_to_entries, atc, parts)
            if entry is not None:
                _add_brand(entry, brand)
                _add_country_id(entry, "NL", reg)

    # --- Sweden: FASS (no INN — skip matching) ---
    # fass_drugs has no reliable INN field; skip

    # --- New Zealand: PHARMAC ---
    print("  pharmac_drugs …")
    for row in load_jsonl("pharmac_drugs", cache_dir, damaged):
        _add_product(canonical, row.get("chemical") or "", "pharmac_drugs", "NZ", separators=r";|\+|\bwith\b|\band\b",
                     brand=(row.get("brand") or "").strip(), id_val=str(row.get("pharmacode") or ""))

    # --- Japan: PMDA ---
    print("  pmda_drugs …")
    for row in load_jsonl("pmda_drugs", cache_dir, damaged):
        _add_product(canonical, row.get("nonproprietary_name") or "", "pmda_drugs", "JP", separators=r";|\+|/|\band\b",
                     brand=(row.get("brand_name") or "").strip())

    # --- Chile: ISP (no INN — skip) ---

    # --- Argentina: ANMAT ---
    print("  anmat_drugs …")
    for row in load_jsonl("anmat_drugs", cache_dir, damaged):
        _add_product(canonical, row.get("nombre_generico") or "", "anmat_drugs", "AR",
                     brand=(row.get("nombre_comercial") or "").strip(), id_val=str(row.get("numero_certificado") or ""))

    # --- Russia: GRLS ---
    print("  grls_drugs …")
    for row in load_jsonl("grls_drugs", cache_dir, damaged):
        _add_product(canonical, row.get("inn_mnn") or "", "grls_drugs", "RU",
                     brand=(row.get("trade_name") or "").strip(), id_val=str(row.get("reg_number") or ""))

    # --- Italy: CODIFA (no INN — skip) ---

    # --- OpenFDA labels (extra brand name source) ---
    print("  openfda_labels …")
    uniis = {row["unii"]: row.get("name") or row.get("preferred_name") or ""
             for source in ("drugbank_open", "who_inn")
             for row in load_jsonl(source, cache_dir, damaged) if row.get("unii")}
    warnings = _Warnings(canonical, shared, uniis)
    for row in load_jsonl("openfda_labels", cache_dir, damaged):
        if isinstance(row.get("substance_name"), str):
            row["substance_name"] = [row["substance_name"]]
        warnings.add(row)
        generic, substances = row.get("generic_name") or "", row.get("substance_name") or []
        names = [generic, *substances]
        if len(_parts(";".join(substances), ";")) > 1:  # only the row of the combination itself
            names = [generic] if len(_parts(generic, _NAME_SEPARATORS)) > 1 else []
        for key in map(normalize, names):
            if key in canonical:
                _add_brand(canonical[key], (row.get("brand_name") or "").strip())
    warnings.settle(complete="openfda_labels" not in incomplete and "openfda_labels" not in damaged)

    print(f"  After country datasets: {len(set(id(v) for v in canonical.values())):,} unique entries")

    # ------------------------------------------------------------------
    # Step 7: TripSit + Erowid (add new psychoactive entries)
    # ------------------------------------------------------------------
    print("Step 7: TripSit + Erowid …")
    for row in load_jsonl("tripsit_drugs", cache_dir, damaged):
        name = row.get("pretty_name") or row.get("slug") or ""
        if not name:
            continue
        key = normalize(name)
        if key not in canonical:
            e = _empty_entry(name)
            canonical[key] = e
            for alias in row.get("aliases", []):
                _index_alias(canonical, shared, e, alias, "tripsit_drugs", first_wins=True)
        else:
            e = canonical[key]
        own = _is_own(e, name)
        if own:
            e["_synonym"].discard("categories")
        elif not e["categories"]:
            e["_synonym"].add("categories")
        e["categories"] += [c for c in row.get("categories", []) if c not in e["categories"]]
        props = row.get("properties") or {}
        summary, earlier = props.get("summary") or row.get("summary"), e["tripsit_summary"]
        if not summary:
            continue
        # The last summary under the name of the row stays in the field.
        last = own or not earlier or "tripsit_summary" in e["_synonym"]
        if last:
            e["tripsit_summary"] = None
        _claim(e, "tripsit_summary", summary, "tripsit_drugs", fill=last, own=own)
        _claim(e, "tripsit_summary", earlier, "tripsit_drugs", fill=False)

    for row in load_jsonl("erowid_substances", cache_dir, damaged):
        name = row.get("name") or ""
        if not name:
            continue
        key = normalize(name)
        if key not in canonical:
            e = _empty_entry(name)
            canonical[key] = e
            for alias in row.get("other_names", []):
                _index_alias(canonical, shared, e, alias, "erowid_substances", first_wins=True)
        else:
            e = canonical[key]
        own = _is_own(e, name)
        if row.get("family") and (not e["categories"] or own and "categories" in e["_synonym"]):
            e["categories"] = [row["family"], *(c for c in e["categories"] if c != row["family"])]
            if own:
                e["_synonym"].discard("categories")
            else:
                e["_synonym"].add("categories")
        if not e["tripsit_summary"] or own and "tripsit_summary" in e["_synonym"]:
            _claim(e, "tripsit_summary", row.get("description"), "erowid_substances", own=own)

    # ------------------------------------------------------------------
    # Step 8: Pronunciations
    # ------------------------------------------------------------------
    print("Step 8: Pronunciations …")
    for row in load_jsonl("wiktionary_pronunciations", cache_dir, damaged):
        key = normalize(row.get("term", ""))
        if key in canonical:
            e, lang, ipa = canonical[key], row.get("language") or "und", row.get("ipa")
            if ipa and _is_own(e, key):
                e["ipa"][lang] = ipa
            elif ipa:  # it is the sound of another word than the name of the row
                e["synonym_pronunciations"].setdefault(key, {}).setdefault("ipa", {})[lang] = ipa

    for row in load_jsonl("cmu_pronunciations", cache_dir, damaged):
        key = normalize(row.get("term", ""))
        if key in canonical and row.get("arpabet"):
            e = canonical[key]
            spoken = e if _is_own(e, key) else e["synonym_pronunciations"].setdefault(key, {})
            if not spoken.get("arpabet"):
                spoken["arpabet"] = row["arpabet"]

    # ------------------------------------------------------------------
    # Step 9: Deduplicate and write
    # ------------------------------------------------------------------
    print("Step 9: Deduplicating and writing …")
    for name in damaged:
        if incomplete.get(name, "no_checkpoint") == "no_checkpoint":
            incomplete[name] = "damaged"
    rows_out = list({id(e): e for e in canonical.values()}.values())
    for entry in rows_out:
        del entry["_origin"], entry["_synonym"]
        entry["incomplete_sources"] = incomplete
        # A later source can confirm a code that was in doubt.
        codes = [c for c in entry["conflicts"].pop("atc_codes", []) if c["value"] not in entry["atc_codes"]]
        if codes:
            entry["conflicts"]["atc_codes"] = codes

    output_path = output_dir / "unified_drugs.jsonl"
    # Until the new manifests are there, the old ones do not speak for the new rows.
    _write_manifests(output_dir, {
        "complete": False, "incomplete_sources": {"unified_drugs": "stopped"},
        "dataset": "unified_drugs", "state": "partial",
        "sources": {"unified_drugs": {"state": "partial", "reason": "stopped"}}})
    _write(output_path, (json.dumps(row, ensure_ascii=False) + "\n" for row in rows_out))
    manifest = {
        "rows": len(rows_out),
        "complete": not incomplete,
        "incomplete_sources": incomplete,
        "missing_optional_sources": missing_optional,
        # The form that harvestkit.publish reads.
        "dataset": "unified_drugs",
        "state": "partial" if incomplete else "complete",
        "sources": {name: {"state": "partial", "reason": _REASONS[losses.get(name, incomplete[name])]}
                    if name in incomplete else {"state": "complete"}
                    for name in SOURCES if name not in missing_optional},
        "damaged_lines": damaged,
        "boxed_warning_labels_without_a_name": warnings.nameless,
        "boxed_warning_labels_of_no_row": warnings.unknown,
    }
    _write_manifests(output_dir, manifest)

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
    print(f"  Boxed warning unknown:   {sum(1 for r in rows_out if r['black_box_warning'] is None):>8,}")
    print(f"  Withdrawn is unknown:    {sum(1 for r in rows_out if r['withdrawn'] is None):>8,}")
    print("=" * 50)


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def main(argv=None) -> None:
    default = os.path.expanduser("~/.cache/metadatarr/scrapers/")
    parser = argparse.ArgumentParser(description="Build unified drugs JSONL dataset")
    parser.add_argument(
        "--output",
        default=default,
        help="Directory to write unified_drugs.jsonl (default: ~/.cache/metadatarr/scrapers/)",
    )
    parser.add_argument("--input", default=default,
                        help="Directory with the harvested JSONL files (default: ~/.cache/metadatarr/scrapers/)")
    args = parser.parse_args(argv)

    output_dir = Path(args.output)
    output_dir.mkdir(parents=True, exist_ok=True)
    build(Path(args.input), output_dir)


if __name__ == "__main__":
    main()
