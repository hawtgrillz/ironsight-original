#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-only
"""Build map_round_start.json: the map trigger chain the official server ran
by itself when a round went live (3b 0a), for maps where it moves an object
players work with F.

    python3 -I tools/map_round_start_from_replays.py [OUT.json]

Cruise: at every round start the server played the 2f chain of the centre
bar (main_start_trg): the bar comes down from the upper deck in ~8 s and its
state ends at (now, 1). Ours never did; the game moved the bar down on its
own, but the server's state stayed (0, 0), so the first press put the bar
back up and brought it down again, and its buttons stopped answering (Oct 25).

Per map: the round starts that ran main_start_trg, with no press by the
recording player in the first WINDOW ms; an event (name + its n-th repeat) is kept when at least
KEEP_SHARE of them have it, at its median time. A map gets a chain only when
the chain has main_start_trg and moves (run_ani_ / mov_obj_) an object that
the map's F triggers (map_triggers.json) also move, and the map has no
ambient tape (map_ambient.json plays those from the round start already).
"""
from __future__ import annotations

import collections
import json
import os
import statistics
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, ROOT)

import repindex  # noqa: E402
from sightline_dev import map_triggers as mt  # noqa: E402

WINDOW = 9000
KEEP_SHARE = 0.6
OUT = os.path.join(ROOT, "sightline_dev", "map_round_start.json")


def starts(map_id: int):
    """Event lists [(ms after 3b 0a, name, payload hex)] of clean round starts."""
    for m in repindex.matches(map="map0%d" % map_id, op=0x98, side="S"):
        msgs = m["msgs"]
        for i, (t, d, op, p) in enumerate(msgs):
            if not (d == "S" and op == 0x3B and len(p) >= 2 and p[1] == 0x0A):
                continue
            ev, clean = [], True
            for t2, d2, op2, p2 in msgs[i + 1:i + 4000]:
                if t2 - t > WINDOW:
                    break
                if d2 == "C" and op2 == 0x98:
                    clean = False
                    break
                if d2 == "S" and op2 in (0x98, 0xC4) and len(p2) > 9:
                    name = mt._split(p2)[0] if op2 == 0x98 else "c4:" + p2[1:9].hex()
                    ev.append((t2 - t, name, p2.hex()))
            if clean and ev:
                yield ev


def chain(map_id: int):
    # the starts where the start trigger ran (not every round start of every
    # mode runs it)
    runs = [ev for ev in starts(map_id) if any(name == "main_start_trg" for _t, name, _h in ev)]
    if not runs:
        return None, 0
    seen = collections.defaultdict(list)       # (name, n) -> [(t, position, hex)]
    for ev in runs:
        k = collections.Counter()
        for i, (t, name, h) in enumerate(ev):
            k[name] += 1
            seen[(name, k[name])].append((t, i, h))
    keep = []
    for (name, n), hits in seen.items():
        if len(hits) >= KEEP_SHARE * len(runs):
            t = int(statistics.median(x[0] for x in hits))
            pos = statistics.median(x[1] for x in hits)
            keep.append((t, pos, hits[0][2]))
    keep.sort(key=lambda r: (r[0], r[1]))     # in the official order
    return [[t, h] for t, _pos, h in keep], len(runs)


def main() -> int:
    out_path = sys.argv[1] if len(sys.argv) > 1 else OUT
    ambient = mt._load(os.path.join(ROOT, "sightline_dev", "map_ambient.json"))
    ambient_maps = set(ambient.get("maps", ambient))
    out = {"comment": " ".join(__doc__.strip().split("\n\n")[2:4]).replace("\n", " "), "maps": {}}
    for map_id, triggers in sorted(mt.DATA.items()):
        if map_id in ambient_maps:
            continue
        movers = mt._stateful_objects(triggers)
        events, n = chain(int(map_id))
        if not events:
            continue
        names = [mt._split(bytes.fromhex(h))[0] for _t, h in events if h.startswith("98")]
        moved = {mt._obj_of(bytes.fromhex(h))[1] for _t, h in events
                 if h.startswith("98") and mt._obj_of(bytes.fromhex(h))
                 and mt._obj_of(bytes.fromhex(h))[0].startswith(("run_ani_", "mov_obj_"))}
        if "main_start_trg" not in names or not (moved & movers):
            continue
        out["maps"][map_id] = {"starts": n, "events": events}
        print(f"{map_id}: {len(events)} events from {n} round starts", file=sys.stderr)
    with open(out_path, "w", encoding="utf-8") as fh:
        json.dump(out, fh, indent=0)
    return 0


if __name__ == "__main__":
    sys.exit(main())
