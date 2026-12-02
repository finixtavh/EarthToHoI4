"""Which GADM field actually holds a division's name, per country and level.

GADM's `NAME_<level>` is normally the romanized endonym (Bayern, Toscana,
Sums'ka) and that is what the tool uses. But for some countries a whole
level carries no name at all, and the placeholder is not always the same
string, so a single "is it 'n.a.'?" test misses most of them. Measured over
GADM 3.6 (every unit of every level, 386,479 of them):

| country / level              | units  | `NAME_<lv>`                       |
|------------------------------|--------|-----------------------------------|
| Tajikistan level 3           |    360 | blank, all of them                |
| Malawi level 3               |  3,126 | "Unknown", all of them            |
| Russia level 3               |  2,562 | "n.a." x2,435, then "104", "105"  |
| Spain level 3 (comarcas)     |    369 | "n.a. (15)" x292                  |
| South Africa level 4         |  4,277 | "1", "10", "11", ... all of them  |
| UAE level 3                  |    530 | "n.a." x183                       |
| India level 3 (taluks)       |  2,340 | "n.a." x147                       |
| Kenya level 2                |    301 | one unit named "805"              |
| Thailand / Cambodia / Burundi|    ... | a few per cent "n.a."             |

Spain is where the user saw it ("states named n.a."): the old test matched a
bare `n.a.` but not `n.a. (15)`, so 292 Spanish comarcas kept the
placeholder as their state name.

So the name field is **chosen per country and per level, from the data**:
every one of that country's entries at that level is read (far more than the
three the user asked for) and each candidate field is scored by the share of
entries it gives a real name to. The candidates, in order:

1. `NAME_<lv>`      -- GADM's own romanized name, right for 99% of cases;
2. `VARNAME_<lv>`   -- its alternative spellings, first variant of the
                       `|`-separated list;
3. `NL_NAME_<lv>`   -- the native-script name, accepted only when it is
                       Latin script (the mod's fonts have no other glyphs).

The first field naming at least `FIELD_MIN_SHARE` of the country's units
wins; when none does, that country / level is **unnamed** (`field_for`
returns None, `unnamed_levels()` lists them for the States tab to report).

A unit the chosen field still leaves unnamed takes **the nearest ancestor
level that names it** -- GADM's own `NAME_<lv>` columns for the coarser
levels sit in the same .dbf, so this costs no extra file. That is the
tool's long-standing fallback (a state must have a name to localise); what
changes here is that the placeholders are now recognised, so it actually
fires. Measured, no alternative field ever rescues a unit whose
`NAME_<lv>` is a placeholder (0 of 2,435 for Russia, 0 of 292 for Spain, 1
of 147 for India), which is why the fallback carries more weight than the
candidate list; the list is there because the scoring, rather than a
hard-coded country table, is what decides.

What counts as a real name (`is_name`): not blank, not a placeholder
(`n.a.`, `n. a.`, `na`, `unknown`, `none`, `null`, `?`, `-`, each optionally
followed by GADM's ` (123)` counter) and not made of digits and punctuation
only ("1", "805", "104" -- a number is an id, not a name).

`level_names(level)["name"]` is the one resolved name array: `states`
(the States tab, its CSV, `province_states.csv`) and `hoi4mod.name_states`
(the localised state names) both read it, so they always agree.
"""
import re
import struct
import threading
import unicodedata
from pathlib import Path

import numpy as np

import core

MAX_LEVEL = 5
# a field must name at least this share of a country's units at a level to be used
FIELD_MIN_SHARE = 0.5
# GADM's placeholders, with its optional " (123)" counter
_PLACEHOLDER = re.compile(r"^(n\.?\s*a\.?|unknown|none|null|\?+|-+)?(\s*\(\s*\d+\s*\))?$", re.I)
# digits and punctuation only: an id, not a name ("1", "805", "104")
_NOT_A_WORD = re.compile(r"^[\W\d_]+$")

_lock = threading.Lock()
_cache = {}


def dbf_columns(path: Path, names):
    """{field: list of str} for some .dbf character fields (numpy, memory-mapped).

    A field the file does not have comes back as a column of empty strings, so
    a caller can ask for every candidate without checking the level first.
    """
    with open(path, "rb") as f:
        head = f.read(32)
        n, hlen, rlen = struct.unpack("<IHH", head[4:12])
        fields, off = {}, 1  # byte 0 of a record = deletion flag
        while True:
            d = f.read(32)
            if not d or d[0] == 0x0D:
                break
            name = d[:11].split(b"\0")[0].decode("ascii")
            length = d[16]
            fields[name] = (off, length)
            off += length
    raw = np.memmap(path, dtype=np.uint8, mode="r", offset=hlen, shape=(n, rlen))
    out = {}
    for name in names:
        if name not in fields:
            out[name] = [""] * n
            continue
        a, ln = fields[name]
        col = np.ascontiguousarray(raw[:, a:a + ln]).view(f"S{ln}").ravel()
        out[name] = [v.decode("utf-8", "replace").strip() for v in col]
    return out


def is_name(value):
    """True when `value` is a real division name: not one of GADM's
    placeholders and not a bare number."""
    v = str(value or "").strip()
    return bool(v) and not _PLACEHOLDER.match(v) and not _NOT_A_WORD.match(v)


def _latin(value):
    """True when every letter of `value` is Latin script (the mod's fonts
    have no other glyphs)."""
    for ch in value:
        if ch.isalpha() and "LATIN" not in unicodedata.name(ch, ""):
            return False
    return True


def candidates(level):
    """The name fields of a GADM level, best first."""
    if level <= 0:
        return ["NAME_0"]
    return [f"NAME_{level}", f"VARNAME_{level}", f"NL_NAME_{level}"]


def _value(field, raw):
    """The name a field holds: VARNAME is a `|`-separated list of spellings
    (GADM puts the main one first), NL_NAME is only usable in Latin script."""
    v = str(raw or "").strip()
    if field.startswith("VARNAME"):
        v = v.split("|")[0].strip()
    elif field.startswith("NL_NAME") and v and not _latin(v):
        return ""
    return v


def _shp_path(level):
    if core.SHAPEFILE_PATH is None:
        return None
    p = core.SHAPEFILE_PATH.parent / f"gadm36_{level}.shp"
    return p if p.exists() else None


def level_names(level):
    """One GADM level's names, or None without its file. Memoized.

    {"name":     the resolved name of every record, in record order
                 (ancestor's name where GADM names the unit itself not at
                 all, "" only when no level names it),
     "own":      the chosen field's own value per record ("" where it is a
                 placeholder) -- what the unit itself is called,
     "field":    {GID_0: the field chosen for that country, None = GADM
                 leaves the whole level unnamed for it},
     "share":    {GID_0: the share of its units the best field names},
     "fallback": {GID_0: how many of its units fell back to an ancestor}}
    """
    with _lock:
        if level in _cache:
            return _cache[level]
    path = _shp_path(level)
    out = None
    if path is not None:
        level = int(level)
        fields = candidates(level)
        # the level's own .dbf also carries NAME_0 .. NAME_<level-1>: the
        # ancestors a unit falls back to, at no extra file read
        ancestors = [f"NAME_{lv}" for lv in range(level - 1, -1, -1)]
        cols = dbf_columns(path.with_suffix(".dbf"), ["GID_0"] + fields + ancestors)
        tags = cols["GID_0"]
        by_tag = {}
        for i, t in enumerate(tags):
            by_tag.setdefault(t, []).append(i)
        own = [""] * len(tags)
        chosen, shares, fell_back = {}, {}, {}
        for tag, rows in by_tag.items():
            best, best_share, best_vals = None, 0.0, None
            for f in fields:
                vals = [(v if is_name(v) else "") for v in (_value(f, cols[f][i]) for i in rows)]
                share = sum(1 for v in vals if v) / len(rows)
                if share > best_share:
                    best, best_share, best_vals = f, share, vals
                if share >= FIELD_MIN_SHARE:
                    break
            chosen[tag] = best if best_share >= FIELD_MIN_SHARE else None
            shares[tag] = best_share
            if best_vals:
                # a unit GADM *does* name keeps its name even where the field
                # is unusable for the country as a whole
                for i, v in zip(rows, best_vals):
                    own[i] = v
            fell_back[tag] = sum(1 for i in rows if not own[i])
        name = list(own)
        for i, v in enumerate(name):
            if v:
                continue
            for f in ancestors:
                a = str(cols[f][i] or "").strip()
                if is_name(a):
                    name[i] = a
                    break
        out = {"name": name, "own": own, "field": chosen, "share": shares, "fallback": fell_back}
    with _lock:
        _cache[level] = out
    return out


def field_for(tag, level):
    """The GADM field holding `tag`'s names at `level`, or None when GADM
    leaves that whole level unnamed for that country."""
    tbl = level_names(level)
    return tbl["field"].get(tag) if tbl else None


def unnamed_levels(tags=None, levels=None):
    """[{tag, level, share, fallback}] for the country / level pairs GADM
    leaves unnamed -- what the States tab reports, so a map whose states fall
    back to their parent division's name says so."""
    out = []
    for lv in (range(1, MAX_LEVEL + 1) if levels is None else levels):
        tbl = level_names(lv)
        if not tbl:
            continue
        for tag, field in tbl["field"].items():
            if field is None and (tags is None or tag in tags):
                out.append({"tag": tag, "level": lv, "share": tbl["share"].get(tag, 0.0),
                            "fallback": tbl["fallback"].get(tag, 0)})
    return sorted(out, key=lambda r: (r["tag"], r["level"]))


if __name__ == "__main__":
    print(f"GADM country / level pairs with no usable name field "
          f"(under {FIELD_MIN_SHARE:.0%} of the country's units named):")
    for r in unnamed_levels():
        print(f"  {r['tag']} level {r['level']}: {r['share']:6.1%} named, "
              f"{r['fallback']} units fall back to an ancestor")
    print("\nper-country field choices other than the plain NAME_<level>:")
    for lv in range(1, MAX_LEVEL + 1):
        tbl = level_names(lv)
        if not tbl:
            continue
        for tag, f in sorted(tbl["field"].items()):
            if f not in (None, f"NAME_{lv}"):
                print(f"  {tag} level {lv}: {f} ({tbl['share'][tag]:.0%})")
