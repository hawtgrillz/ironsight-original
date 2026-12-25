#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-only
"""Oceanfront's gangways across the canal, for the bots while they are out
(sightline_dev/map_nav.json "oceanfront", ship_decks.json "walkways").

    python3 tools/ocean_walkways_from_replays.py [--write]

Nov 10, a player (their picture): a report. Two gangways cross the canal before
the ship comes in: one at x ~ 2,700-3,000 (feet ~720), one at x ~ -2,950
(feet ~460-530). Official players walked them from the round start until the
ship docked (last steps on them 29-71 s and 10-66 s after
run_ani_start_ani2ma1, 62 recordings) and never after it, so the bots'
paths (official steps, tools/nav_from_replays.py) had no point on them.

This adds them: official steps taken on them in the first WALK_UNTIL s of a
round, binned as nav_from_replays does (a node per CELL x Y_CELL x CELL cell
seen MIN_SEEN times, linked where someone walked from one to the next, both
ways where level), joined to the path points players walked on to or off
from. hazards.ship_blocked_links closes the links onto them from
ENTER_CLOSE s and every link of theirs from GONE s after the ship sets off.
Points the sight grid puts over open water are left out. Re-run after
rebuilding the Oceanfront nav (it appends to it, and replaces its own earlier
points).

Nov 21 (a player): steps after the east gates open (27 s) were
taken on the ship sailing through, so WALK_UNTIL took some in; ship_decks.json
"walkway_groups" (hand-written, kept by this tool) gives each gangway its own
times (hazards._walkway_groups, match_settings "bot_gangway_times")."""
from __future__ import annotations

import argparse
import collections
import json
import math
import os
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)

import protocol_diff as pd  # noqa: E402
import repindex  # noqa: E402

NAV = os.path.join(ROOT, "sightline_dev", "map_nav.json")
DECKS = os.path.join(ROOT, "sightline_dev", "ship_decks.json")
START = b"run_ani_start_ani2ma1"
CELL, Y_CELL, STEP_MAX = 200.0, 150.0, 250.0
# (x0, x1, z0, z1, y0, y1) of each gangway, from where players stood early
# and never once the ship was in (tools/... analysis, Nov 10)
AREAS = {"east": (2600, 3200, -1400, 400, 450, 800),
         "west": (-3000, -2800, -600, -200, 400, 600)}
WALK_UNTIL = 58.0
MIN_SEEN = 3
ENTER_CLOSE, GONE = 58.0, 68.0


def key(p):
    return (int(p[0] // CELL), int(p[1] // Y_CELL), int(p[2] // CELL))


def area_of(p):
    for name, (x0, x1, z0, z1, y0, y1) in AREAS.items():
        if x0 <= p[0] < x1 and z0 <= p[2] < z1 and y0 <= p[1] <= y1:
            return name
    return None


def runs(paths):
    """Each player's steps in the first WALK_UNTIL s of a round, as runs of
    (x, y, z) less than STEP_MAX apart."""
    out = []
    for m in pd.official_matches(paths):
        starts = [t for t, d, op, pl in m["msgs"] if d == "S" and op == 0x98 and START in pl]
        last = {}
        for t, d, op, pl in m["msgs"]:
            if op != 0xC7 or d != "S":
                continue
            s0 = max((s for s in starts if s <= t), default=None)
            if s0 is None or (t - s0) / 1000.0 > WALK_UNTIL:
                last.clear()
                continue
            for fl, ent, _st, e in pd.c7_entries(pl):
                if not fl & 2 or len(e) < 21:
                    continue
                mf = struct.unpack_from("<I", e, 7)[0]
                if (mf & 0xFFFF) == 0x0300 and mf >> 24:
                    last.pop(ent, None)
                    continue
                pos = struct.unpack_from("<3h", e, 15)
                run = last.get(ent)
                if run is not None and math.dist(run[-1], pos) <= STEP_MAX:
                    if run[-1] != pos:
                        run.append(pos)
                else:
                    run = [pos]
                    out.append(run)
                    last[ent] = run
    return out


SNAP_SIDE, SNAP_UP = 300.0, 120.0     # a step this near a path point is on it
GAP_STEPS = 4                          # steps between a gangway and the path point it reached


def _snapper(nav_nodes):
    grid = collections.defaultdict(list)
    for i, n in enumerate(nav_nodes):
        grid[(int(n[0] // CELL), int(n[2] // CELL))].append(i)

    def snap(p):
        best = None
        cx, cz = int(p[0] // CELL), int(p[2] // CELL)
        for dx in (-2, -1, 0, 1, 2):
            for dz in (-2, -1, 0, 1, 2):
                for i in grid.get((cx + dx, cz + dz), ()):
                    n = nav_nodes[i]
                    side = math.hypot(n[0] - p[0], n[2] - p[2])
                    if side <= SNAP_SIDE and abs(n[1] - p[1]) <= SNAP_UP and (best is None or side < best[0]):
                        best = (side, i)
        return None if best is None else best[1]
    return snap


def _floating_check():
    """bots._floating with Oceanfront's sight grid (a gangway point the grid
    puts over open water would be pruned at load, bots.prune_floating, and
    with it every part of the paths not joined to the largest one), or a
    check that keeps everything when the grid isn't there."""
    try:
        sys.path.insert(0, ROOT)
        from sightline_dev import bots, sight3d
        grid = sight3d.grid_for("oceanfront")
    except Exception:
        grid = None
    if grid is None:
        return lambda n: False
    return lambda n: bots._floating(grid, n)


def build(nav_nodes, all_runs, floating=lambda n: False):
    snap = _snapper(nav_nodes)
    sums = collections.defaultdict(lambda: [0.0, 0.0, 0.0, 0])
    links = collections.defaultdict(set)          # ("w", key) / ("n", index) -> same
    for run in all_runs:
        prev, prev_y, gap = None, 0, 0
        for p in run:
            if area_of(p) is not None:
                k = key(p)
                s = sums[k]
                s[0] += p[0]; s[1] += p[1]; s[2] += p[2]; s[3] += 1
                cur = ("w", k)
            else:
                i = snap(p)
                cur = None if i is None else ("n", i)
            if cur is None:
                gap += 1
                if gap > GAP_STEPS:
                    prev = None
                continue
            if prev is not None and cur != prev and ("w" in (cur[0], prev[0])):
                links[prev].add(cur)
                if abs(p[1] - prev_y) < 60:
                    links[cur].add(prev)
            prev, prev_y, gap = cur, p[1], 0
    keep = sorted(k for k, s in sums.items() if s[3] >= MIN_SEEN
                  and not floating([s[0] / s[3], s[1] / s[3], s[2] / s[3]]))
    # only walkway nodes that reach the paths (through other walkway nodes)
    ok = set(keep)
    reach = set()
    for k in keep:
        seen, stack, hit = {("w", k)}, [("w", k)], False
        while stack:
            u = stack.pop()
            for v in links[u]:
                if v[0] == "n":
                    hit = True
                elif v[1] in ok and v not in seen:
                    seen.add(v)
                    stack.append(v)
        if hit:
            reach.add(k)
    keep = [k for k in keep if k in reach]
    base = len(nav_nodes)
    index = {("w", k): base + i for i, k in enumerate(keep)}
    nodes = [[round(sums[k][0] / sums[k][3]), round(sums[k][1] / sums[k][3]), round(sums[k][2] / sums[k][3])]
             for k in keep]
    pairs = set()
    for u, vs in links.items():
        for v in vs:
            a = index.get(u) if u[0] == "w" else u[1]
            b = index.get(v) if v[0] == "w" else v[1]
            if a is not None and b is not None and a != b:
                pairs.add((a, b))
    return nodes, pairs


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--write", action="store_true")
    args = ap.parse_args()
    nav_all = json.load(open(NAV, encoding="utf-8"))
    nav = nav_all["oceanfront"]
    decks = json.load(open(DECKS, encoding="utf-8"))
    d = decks["maps"]["1007"]
    old = {tuple(p) for p in (d.get("walkways") or {}).get("points") or ()}
    if old:
        # drop an earlier run's points and their links
        keep = [i for i, n in enumerate(nav["nodes"]) if tuple(n) not in old]
        index = {o: i for i, o in enumerate(keep)}
        nav["edges"] = [[index[v] for v in nav["edges"][o] if v in index] for o in keep]
        nav["nodes"] = [nav["nodes"][o] for o in keep]
    paths = repindex.files(map="map01007")
    nodes, pairs = build(nav["nodes"], runs(paths), _floating_check())
    base = len(nav["nodes"])
    nav["nodes"] += nodes
    nav["edges"] += [[] for _ in nodes]
    for a, b in sorted(pairs):
        if b not in nav["edges"][a]:
            nav["edges"][a].append(b)
    nav["edges"] = [sorted(es) for es in nav["edges"]]
    joins = sorted({(a, b) for a, b in pairs if (a < base) != (b < base)})
    print(len(paths), "recordings;", len(nodes), "gangway nodes,", len(pairs), "links,",
          len(joins), "of them to or from the paths")
    for n in nodes:
        print("  ", n, "east" if n[0] > 0 else "west")
    if args.write:
        # by position: the server renumbers the points when it prunes the
        # paths at load (bots.prune_floating / prune_nav)
        d["walkways"] = {"points": nodes, "enter_close": ENTER_CLOSE, "gone": GONE}
        with open(DECKS, "w", encoding="utf-8") as fh:
            json.dump(decks, fh, indent=1)
            fh.write("\n")
        with open(NAV, "w", encoding="utf-8") as fh:
            json.dump(nav_all, fh)
    return 0


if __name__ == "__main__":
    sys.exit(main())
