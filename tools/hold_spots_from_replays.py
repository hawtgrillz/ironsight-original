# SPDX-License-Identifier: AGPL-3.0-only
"""Where official players stopped and held an angle (sightline_dev/map_holds.json).

  python3 tools/hold_spots_from_replays.py OUT.json [--mode 1]

Nov 26: in the official
Team Deathmatch recordings a living player spent about 17 % of the time
standing on one spot (within HOLD_RADIUS for HOLD_MIN seconds or more,
median 5 s, 90 % under 13-17 s), and moved less than 2 m in 10 s about
7 % of the time; our bots did that 1-5 % of the time: they hardly ever
stopped to watch an angle. This lists, per map, the spots players held,
each with the way they faced most of the time there.

A hold: one character's states (other players' C7 entries and the
recorder's own 84) staying within HOLD_RADIUS of the first one for
HOLD_MIN..HOLD_MAX seconds. Holds in the first SPAWN_SKIP seconds after a
character (re)appears are left out (the spawn wait, the round's start),
and so are dead bodies. Holds go into HOLD_CELL cells and 8 yaw sectors;
a cell and sector held at least MIN_HOLDS times is a spot (FEW_HOLDS on a
map with fewer than MIN_SPOTS such spots: Island, Ironwork, Station and
Outpost have only a few recordings, Nov 27):
[x, y, z, yaw degrees, holds, median seconds] (the average place and the
circular average of the yaw, the state's u16 at entry offset 23)."""
from __future__ import annotations

import argparse
import collections
import json
import math
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import protocol_diff as pd   # noqa: E402
import nav_from_replays as nf   # noqa: E402
import repindex   # noqa: E402

HOLD_RADIUS = 150.0     # cm
HOLD_MIN = 3.0          # s
HOLD_MAX = 30.0         # s (longer: away from the keyboard)
SPAWN_SKIP = 4.0        # s after a character (re)appears
GAP_MAX = 2.0           # s between states of one run
STEP_MAX = 300.0        # cm between states of one run
HOLD_CELL = 200.0       # cm
MIN_HOLDS = 3
MIN_SPOTS = 25          # a map with fewer spots than this (few recordings) takes cells held twice too
FEW_HOLDS = 2


def _yaw_deg(u: int) -> float:
    return (u / 65536.0 * 360.0 + 180.0) % 360.0 - 180.0


def tracks(match):
    """{entity: [(t ms, (x, y, z) or None, yaw degrees)]}"""
    trk = collections.defaultdict(list)
    for t, d, op, p in match["msgs"]:
        if op == 0xC7 and d == "S":
            for fl, ent, st, e in pd.c7_entries(p):
                if not fl & 2 or len(e) < 25:
                    continue
                mf = struct.unpack_from("<I", e, 7)[0]
                if (mf & 0xFFFF) == 0x0300 and mf >> 24:
                    trk[ent].append((t, None, 0.0))
                    continue
                trk[ent].append((t, struct.unpack_from("<3h", e, 15), _yaw_deg(struct.unpack_from("<H", e, 23)[0])))
        elif op == 0x84 and d == "C" and len(p) >= 32 and p[2] & 2:
            # the recorder: u8 seq, u8 flags, u32 entity, then the same block (pos +9, yaw +17)
            ent = struct.unpack_from("<I", p, 3)[0]
            trk[ent].append((t, struct.unpack_from("<3h", p, 16), _yaw_deg(struct.unpack_from("<H", p, 24)[0])))
    return trk


def runs_of(pts):
    run, out = [], []
    for t, pos, yaw in pts:
        if pos is None or (run and (t - run[-1][0] > GAP_MAX * 1000 or math.dist(pos, run[-1][1]) > STEP_MAX)):
            if len(run) > 1:
                out.append(run)
            run = [] if pos is None else [(t, pos, yaw)]
            continue
        run.append((t, pos, yaw))
    if len(run) > 1:
        out.append(run)
    return out


def holds_of(run):
    """[(x, y, z, yaw, seconds)] for one run."""
    out = []
    t0 = run[0][0]
    i = 0
    while i < len(run):
        j = i
        while j + 1 < len(run) and math.dist(run[j + 1][1], run[i][1]) <= HOLD_RADIUS:
            j += 1
        dur = (run[j][0] - run[i][0]) / 1000.0
        if HOLD_MIN <= dur <= HOLD_MAX and (run[i][0] - t0) / 1000.0 >= SPAWN_SKIP:
            seg = run[i:j + 1]
            x = sum(p[1][0] for p in seg) / len(seg)
            y = sum(p[1][1] for p in seg) / len(seg)
            z = sum(p[1][2] for p in seg) / len(seg)
            sx = sum(math.cos(math.radians(p[2])) for p in seg)
            sz = sum(math.sin(math.radians(p[2])) for p in seg)
            out.append((x, y, z, math.degrees(math.atan2(sz, sx)), dur))
        i = j + 1
    return out


def build(paths):
    names = nf.map_names()
    cells = collections.defaultdict(lambda: collections.defaultdict(list))
    for path in paths:
        mid = nf.map_of(path)
        name = names.get(mid)
        if name is None:
            continue
        for match in pd.official_matches([path]):
            for ent, pts in tracks(match).items():
                for run in runs_of(pts):
                    for h in holds_of(run):
                        sector = int(((h[3] + 180.0) % 360.0) // 45.0)
                        key = (int(h[0] // HOLD_CELL), int(h[1] // 150.0), int(h[2] // HOLD_CELL), sector)
                        cells[name][key].append(h)
    out = {}
    for name, cs in sorted(cells.items()):
        need = MIN_HOLDS
        if sum(1 for hs in cs.values() if len(hs) >= MIN_HOLDS) < MIN_SPOTS:
            need = FEW_HOLDS
        rows = []
        for key, hs in cs.items():
            if len(hs) < need:
                continue
            x = sum(h[0] for h in hs) / len(hs)
            y = sum(h[1] for h in hs) / len(hs)
            z = sum(h[2] for h in hs) / len(hs)
            sx = sum(math.cos(math.radians(h[3])) for h in hs)
            sz = sum(math.sin(math.radians(h[3])) for h in hs)
            durs = sorted(h[4] for h in hs)
            rows.append([round(x), round(y), round(z), round(math.degrees(math.atan2(sz, sx)), 1),
                         len(hs), round(durs[len(durs) // 2], 1)])
        rows.sort(key=lambda r: -r[4])
        out[name] = rows
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("out")
    ap.add_argument("--mode", type=int, default=1)
    a = ap.parse_args()
    maps = build(repindex.files(mode=a.mode))
    doc = {"comment": __doc__.strip().splitlines()[0] + " [x, y, z, yaw, holds, median s] per map.", "maps": maps}
    with open(a.out, "w") as fh:
        json.dump(doc, fh, separators=(",", ":"))
    for name, rows in maps.items():
        print(f"{name:12} {len(rows):5} spots, {sum(r[4] for r in rows):6} holds")
    return 0


if __name__ == "__main__":
    sys.exit(main())
