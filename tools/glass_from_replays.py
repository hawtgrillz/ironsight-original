#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-only
"""Where the breakable windows are, from the official recordings, for the
bots' shots (sightline_dev/map_glass.json, login_flow.bot_shot_glass).

    python3 tools/glass_from_replays.py [--write]

Every HitStaticObject 9d a recording player's game sent names the object it
hit (8-byte key) and the shot (eyes, direction, distance), so where the
bullet struck (login_flow.static_hit_point). An object's box is the extent of
those points, MARGIN cm wider each way, for objects hit at least MIN_HITS
times that are neither sturdy (cars, vans, gates: static_hp.json) nor
explosive (barrels). Breakable windows are props, not part of the level's
meshes, so the bots' sight grid doesn't have them and their shots went
straight through without breaking them (Oct 30).
"""
from __future__ import annotations

import argparse
import collections
import json
import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, ROOT)

OUT = os.path.join(ROOT, "sightline_dev", "map_glass.json")
MIN_HITS = 2
MARGIN = 20.0


def collect() -> dict:
    import protocol_diff as pd
    import repindex
    from sightline_dev import login_flow as lf
    hits: dict = collections.defaultdict(lambda: collections.defaultdict(list))
    for path in repindex.files():
        e = repindex.entry(path) or {}
        for m in pd.official_matches([path]):
            mp = str(m.get("map") or e.get("map") or "")[-4:]
            if not mp.isdigit():
                continue
            for _t, d, op, p in m["msgs"]:
                if d != "C" or op != 0x9D or len(p) < 43:
                    continue
                pt = lf.static_hit_point(p)
                if all(math.isfinite(v) and abs(v) < 30000 for v in pt):
                    hits[mp][bytes(p[5:13]).hex()].append(pt)
    out = {}
    for mp, keys in sorted(hits.items()):
        sturdy = lf.STATIC_HP_BY_MAP.get(mp, {})
        rows = []
        for k, pts in sorted(keys.items()):
            key = bytes.fromhex(k)
            if len(pts) < MIN_HITS or key in sturdy or lf.explodes(key):
                continue
            box = []
            for i in range(3):
                box += [round(min(p[i] for p in pts) - MARGIN), round(max(p[i] for p in pts) + MARGIN)]
            rows.append([k] + box)
        if rows:
            out[mp] = rows
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--write", action="store_true")
    a = ap.parse_args()
    got = collect()
    print({mp: len(v) for mp, v in got.items()}, sum(len(v) for v in got.values()), "objects")
    if a.write:
        with open(OUT, "w", encoding="utf-8") as fh:
            json.dump({"comment": "Breakable windows and other light breakables per map: [key, xmin, xmax, "
                                  "ymin, ymax, zmin, zmax] (cm), from the official hits on them "
                                  "(tools/glass_from_replays.py).", "maps": got}, fh, separators=(",", ":"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
