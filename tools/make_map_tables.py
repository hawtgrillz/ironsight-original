#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-only
"""Our own two map tables, made from the game's files and the official recordings.

    python3 tools/make_map_tables.py GAME_DATA_DIR [--recordings DIR ...] [--out DIR] [--check]

You need the game itself: GAME_DATA_DIR is the data folder of your own installed Ironsight (map_<name>.wpg), or a folder of
unpacked <name>.bsn files. The archives' level files aren't encrypted, so duel_tables.py's reader opens them; nothing else
in an archive is read, and no key of the game's is needed or comes with this. The health of the models comes from official
recordings (--recordings), else from the map_objects.json that is already there.
Every map comes from its level file (the two Duel maps: see --duel). Writes sightline_dev/map_objects.json and sightline_dev/spawn_groups.json;
--check writes nothing and says whether the two files here are what the game's files give.

map_objects.json: every breakable object of a level with its full health, in the level's own order. The official
servers sent this whole list (C0: u32 count, then 8 bytes of object key and an f32 of health left each) to a player who
came in, right before JoinGame; an object already broken had 0. In all 20 recorded maps the list is the level's type-35
nodes, every one, in file order. The level doesn't have the health. The recordings do: each model has one value
wherever it stands ("model_health", read again when --recordings is given; the highest one seen, since a recording can
begin in the middle of a match with things already broken).

spawn_groups.json: the level's spawn nodes (type 7, group in the body's first u32), on the level's own spot:
    group 0 / 1    where NAF / EDEN start ("naf", "eden"); the ones named *_ctf_*, attack_b*, def_b* belong to other
                   modes or a later stage ("naf_more", "eden_more")
    group 2        where both teams come back ("shared")
    group 3        "anyone": in the level, never used in the recordings
    check_*, mis*_sp*, suv_sp*, aispawn*: a Mission's own points ("mission"); no respawn in the recordings was on one
                   (Airport 786 respawns, Mart 1229). aispawn* are in group 3 and stay there.
A respawn puts the player (-50, 0, +50) from the point ("respawn_shift"): 12143 of 13061 on group 2, 879 more at
(-5, 0, +50), none on the point itself. A match or round start puts them on the point. The other groups (vs screens, drops) are not used here.

--duel FILE: what duel_tables.py wrote on a PC with the game (the two Duel maps' level files read there). Without a level
file or that, the two come from TAKEN: read on Oct 26 from the same two level files and from 11 official Duel
recordings, by us.
"""
from __future__ import annotations

import argparse
import collections
import glob
import json
import os
import re
import struct
import sys
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)

import bsn  # noqa: E402
import duel_tables  # noqa: E402
import objkeys  # noqa: E402

DATA = os.path.join(ROOT, "sightline_dev")
LEVELS = {
    "titan": 1001, "observatory": 1004, "skypark": 1005, "mart": 1006, "oceanfront": 1007, "ironwork": 1008,
    "dam": 1009, "outpost": 1011, "broadcast": 1013, "island": 1014, "farm": 1015, "hide": 1016, "airport": 1017,
    "tower": 1019, "cruise": 1020, "downtown": 1021, "rust": 1022, "duel": 1023, "station": 1024, "haruyama": 1025,
    "airport_duel": 1026, "paloo": 1027, "gas_station": 1028,
}
BREAKABLE, SPAWN = 35, 7
# (Oct 26) the starts from the level files; the shared points
# are where the 11 recordings' players came back, less the respawn shift. The breakables: Duel's are its six drums
# (map_barrels.json, keys from its level file), the same six as in the 2019 build's Duel, whose file is at hand; Airport
# Duel is a piece of Airport, with Airport's own three monitors and without the two Demolition targets.
TAKEN = {
    "duel": ({"naf": [[307, 15, -2365]], "eden": [[-332, 22, 2374]],
              "shared": [[1164, 15, -2110], [-781, 25, -2274], [58, 27, 2356], [655, 25, 2375], [-152, 17, -2329],
                         [-1209, 22, 2033]]},
             [("exp_%d" % i, "prop\\drum\\drum01_v06.b3d") for i in range(1, 7)]),
    "airport_duel": ({"naf": [[-2779, 485, 1526]], "eden": [[-2874, 425, -2396]],
                      "shared": [[-2438, 485, 1284], [-3198, 495, 1527], [-2634, 430, -2354], [-3231, 425, -2213]]},
                     None),
}
RESPAWN_SHIFT = [-50, 0, 50]
OTHER_MODES = re.compile(r"_ctf_|^attack_b|^def_b")
MISSION = re.compile(r"^check_|^mis\d*_sp|^suv_sp")


def level_files(folder: str) -> dict:
    """{level name: the .bsn's bytes}."""
    out = {}
    for name in LEVELS:
        plain = os.path.join(folder, name + ".bsn")
        pack = os.path.join(folder, f"map_{name}.wpg")
        if os.path.exists(plain):
            with open(plain, "rb") as fh:
                out[name] = fh.read()
        elif os.path.exists(pack):
            try:
                out[name] = duel_tables.level_bytes(pack, name)
            except (duel_tables.Err, struct.error, zlib.error) as exc:
                raise SystemExit(f"{pack}: {exc}. Unpack its {name}.bsn yourself and give the folder it is in.")
    return out


def breakables(level) -> list:
    """[(object name, model path)] in the level's order."""
    return [(objkeys.name_of(bytes(n.key)), n.model().lower()) for n in level.nodes if n.type == BREAKABLE]


def spawn_nodes(level) -> list:
    """[(name, group, (x, y, z))] in the level's order."""
    return [(objkeys.name_of(bytes(n.key)) or "", struct.unpack_from("<I", n.raw, 57)[0], n.pos)
            for n in level.nodes if n.type == SPAWN]


def groups(nodes: list) -> dict:
    out = {k: [] for k in ("naf", "eden", "naf_more", "eden_more", "shared", "anyone", "mission")}
    for name, group, pos in nodes:
        if group > 3:
            continue
        at = [round(v) for v in pos]
        if MISSION.search(name):
            out["mission"].append(at)
        elif group < 2:
            out[("naf", "eden")[group] + ("_more" if OTHER_MODES.search(name) else "")].append(at)
        else:
            out[("shared", "anyone")[group - 2]].append(at)
    return {k: v for k, v in out.items() if v}


def recorded_health(files: list, levels: dict) -> tuple[dict, dict]:
    """({model: health}, {level name: recordings}) from the official recordings. Stops on anything that breaks the
    rule: another list than the level's, or one model with two values."""
    import protocol_diff
    from nav_from_replays import map_of
    by_id = {LEVELS[n]: n for n in levels}
    best, used = collections.defaultdict(dict), collections.Counter()
    for path in files:
        name = by_id.get(map_of(path))
        if name is None:
            continue
        for match in protocol_diff.official_matches([path]):
            for _t, side, op, payload in match["msgs"]:
                if op != 0xC0 or side != "S":
                    continue
                raw = bytes(payload)
                rows = [struct.unpack_from("<8sf", raw, 5 + 12 * i) for i in range(struct.unpack_from("<I", raw, 1)[0])]
                if [objkeys.name_of(k) for k, _hp in rows] != [o for o, _m in breakables(levels[name])]:
                    raise SystemExit(f"{os.path.basename(path)}: not {name}'s list of breakables")
                used[name] += 1
                for i, (_k, hp) in enumerate(rows):
                    best[name][i] = max(best[name].get(i, 0.0), hp)
    seen = collections.defaultdict(set)
    for name, row in best.items():
        for i, (_o, model) in enumerate(breakables(levels[name])):
            if row[i] > 0:
                seen[model].add(round(row[i], 3))
    two = {m: sorted(v) for m, v in seen.items() if len(v) > 1}
    if two:
        raise SystemExit(f"models with more than one full health: {two}")
    return {m: v.pop() for m, v in sorted(seen.items())}, dict(used)


def number(v: float):
    return int(v) if v == int(v) else v


def rows_text(value, indent: str) -> str:
    """JSON with one line a list or object of plain values."""
    if isinstance(value, dict) and any(isinstance(v, (dict, list)) for v in value.values()):
        inner = ",\n".join(f"{indent} {json.dumps(k)}: {rows_text(v, indent + ' ')}" for k, v in value.items())
        return "{\n" + inner + "\n" + indent + "}"
    return json.dumps(value)


def duel_maps(path, airport) -> dict:
    """{level name: (spawn groups, breakables, where from)} for the two Duel maps, from duel_tables.py's file, else TAKEN."""
    read = {}
    if path:
        with open(path, encoding="utf-8") as fh:
            read = json.load(fh)
    out = {}
    for name, (spawns, things) in TAKEN.items():
        row = read.get(name) or {}
        if "spawns" in row:
            out[name] = (groups([(n or "", g, (x, y, z)) for n, g, x, y, z in row["spawns"]]),
                         [tuple(b) for b in row["breakables"]], "the level file, read on a PC")
        elif things is not None or airport is not None:
            out[name] = (spawns, things or [b for b in breakables(airport) if not b[0].startswith("snd_tar")],
                         "taken on Oct 26")
    return out


def make(folder: str, recordings: list, old_health: dict, duel=None) -> tuple[dict, dict, list]:
    levels = {n: bsn.Level(d) for n, d in level_files(folder).items()}
    if not levels:
        raise SystemExit(f"{folder}: no map_<name>.wpg and no <name>.bsn here. Give the data folder of an installed Ironsight.")
    health, used = recorded_health(recordings, levels) if recordings else (dict(old_health), {})
    if not health:
        raise SystemExit("no health of the models: give the official recordings with --recordings")
    objects, spawns, notes = {}, {}, []
    duels = duel_maps(duel, levels.get("airport"))
    for name in LEVELS:
        if name in levels:
            here, things, source = groups(spawn_nodes(levels[name])), breakables(levels[name]), "its level file"
        elif name in duels:
            here, things, source = duels[name]
        else:
            notes.append(f"{name}: no level file")
            continue
        unknown = sorted({m for _o, m in things if m not in health})
        if unknown:
            raise SystemExit(f"{name}: no health known for {unknown}")
        if any(o is None for o, _m in things) or len({o for o, _m in things}) != len(things):
            raise SystemExit(f"{name}: a breakable without a name of its own")
        objects[name] = {o: number(health[m]) for o, m in things}
        spawns[name] = here
        notes.append(f"{name}: {source}; {len(things)} breakables, recordings {used.get(name, 0)}, "
                     + ", ".join(f"{k} {len(v)}" for k, v in spawns[name].items()))
    about = "Made by tools/make_map_tables.py from the game's level files"
    return ({"about": about + " and the official recordings (health): every breakable object, full health.",
             "ids": {n: LEVELS[n] for n in objects}, "model_health": {m: number(v) for m, v in health.items()},
             "levels": objects},
            {"about": about + ": spawn points on the level's own spot, in cm.",
             "ids": {n: LEVELS[n] for n in spawns}, "respawn_shift": RESPAWN_SHIFT, "levels": spawns}, notes)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("folder")
    ap.add_argument("--recordings", nargs="*", default=[], help="folders with official .rep files")
    ap.add_argument("--duel", help="duel_tables.py's file")
    ap.add_argument("--out", default=DATA)
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args()
    reps = sorted(f for d in a.recordings for f in glob.glob(os.path.join(d, "**", "*.rep"), recursive=True))
    paths = [os.path.join(a.out, n) for n in ("map_objects.json", "spawn_groups.json")]
    old = []
    for p in paths:
        try:
            with open(p, encoding="utf-8") as fh:
                old.append(json.load(fh))
        except OSError:
            old.append({})
    *new, notes = make(a.folder, reps, old[0].get("model_health") or {}, a.duel)
    print("\n".join(notes))
    if a.check:
        # a level whose file isn't at hand is not looked at
        bad = [n for o, w in zip(old, new) for n in w["levels"] if (o.get("levels") or {}).get(n) != w["levels"][n]]
        print("different:", ", ".join(sorted(set(bad)))) if bad else print("the same")
        return 1 if bad else 0
    for p, before, value in zip(paths, old, new):
        for n, row in (before.get("levels") or {}).items():
            value["levels"].setdefault(n, row)                 # kept: made in an earlier run
        value["levels"] = {n: value["levels"][n] for n in LEVELS if n in value["levels"]}
        value["ids"] = {n: LEVELS[n] for n in value["levels"]}
        with open(p, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(rows_text(value, "") + "\n")
        print("wrote", p)
    return 0


if __name__ == "__main__":
    sys.exit(main())
