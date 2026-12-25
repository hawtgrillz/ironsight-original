# SPDX-License-Identifier: AGPL-3.0-only
"""Path points official players used that the bots' paths (map_nav.json) don't have: upper floors, rooftops and
catwalks where players stood and held angles (Dec 6).

map_nav.json came from the game's own AI navigation mesh (polygon centres); in places the original players went,
the mesh has nothing: Hide's busiest hold spot (22 holds) sits 3.2 m above the nearest path point, Ironwork's
upper walkways 5.5 m. A path graph built from the players' own tracks (tools/nav_from_replays.py, 2 m cells) has
them. This adds to each map's paths the track cells that are more than 4 m from every path point at their height and that players used
enough, with the links players walked between them and to the nearest existing points. Existing points keep their
numbers (other data refers to them: Rust's "grounded", "keep_links", the airborne layer); the new ones come after.
The server applies it at map load (match setting "nav_replay_extra"); the usual checks then run on the whole graph
(links through walls, climbs players never made, floating points).

  python3 -I tools/nav_extra_from_replays.py [--maps a,b] [--out sightline_dev/map_nav_extra.json]
"""
from __future__ import annotations

import argparse
import collections
import json
import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import nav_from_replays as nf  # noqa: E402

COVER_XZ = 400.0       # cm: a track cell this close (across) to a path point ...
COVER_Y = 120.0        # ... and this close in height is already covered
MIN_SAMPLES = 40       # player states in a cell (10 a second): about 4 s of player time over all recordings
JOIN_XZ = 450.0        # cm: a new point's link to the old graph goes to the nearest old point this close
JOIN_Y = 150.0
MAX_RISE = 120.0       # cm a link may climb: a jump (bots.CLIMB_MAX_RISE), or a slope up to MAX_SLOPE (rise / across)
MAX_SLOPE = 1.0
# (Dec 6: 13 bot_air + 7 bot_jump on Station in 3 matches, none the day before) players stood
# on the trains: 62 of Station's 129 added points were train roofs over the two tracks, in the air once the
# train is gone. Maps whose players stood on moving things are left out (Oceanfront's ship deck has its own rule).
SKIP_MAPS = {"station"}


def cells(runs):
    """{cell key: [sx, sy, sz, n]} and {cell: set(next cells walked into)} (nav_from_replays.build's binning)."""
    sums = collections.defaultdict(lambda: [0.0, 0.0, 0.0, 0])
    links = collections.defaultdict(set)
    for run in runs:
        prev, prev_y = None, 0
        for p in run:
            k = nf.key(p)
            s = sums[k]
            s[0] += p[0]; s[1] += p[1]; s[2] += p[2]; s[3] += 1
            if prev is not None and prev != k:
                links[prev].add(k)
                if abs(p[1] - prev_y) < 60:
                    links[k].add(prev)
            prev, prev_y = k, p[1]
    return sums, links


def extra_for(nav: dict, runs) -> dict:
    nodes = nav.get("nodes") or []
    if not nodes or not runs:
        return {"nodes": [], "links": []}
    grid = collections.defaultdict(list)
    for i, n in enumerate(nodes):
        grid[(int(n[0] // 400), int(n[2] // 400))].append(i)

    def nearest(p, rxz, ry):
        gx, gz = int(p[0] // 400), int(p[2] // 400)
        best, bd = None, rxz
        for dx in (-1, 0, 1):
            for dz in (-1, 0, 1):
                for i in grid.get((gx + dx, gz + dz), ()):
                    n = nodes[i]
                    if abs(n[1] - p[1]) > ry:
                        continue
                    d = math.hypot(n[0] - p[0], n[2] - p[2])
                    if d <= bd:
                        best, bd = i, d
        return best

    sums, links = cells(runs)
    pos = {k: (s[0] / s[3], s[1] / s[3], s[2] / s[3]) for k, s in sums.items() if s[3] >= 2}
    new = {k for k, p in pos.items() if sums[k][3] >= MIN_SAMPLES and nearest(p, COVER_XZ, COVER_Y) is None}
    # a new cell's stand-in in the old graph: the nearest old point (for links into and out of the new part)
    old_of = {}
    for k, p in pos.items():
        if k not in new:
            j = nearest(p, JOIN_XZ, JOIN_Y)
            if j is not None:
                old_of[k] = j
    # cells that can get back to the old graph (walking forward from them) ...
    back_adj = collections.defaultdict(set)
    for u, vs in links.items():
        for v in vs:
            back_adj[v].add(u)
    can_leave = set(k for k in new if any(v in old_of for v in links[k]))
    stack = list(can_leave)
    while stack:
        v = stack.pop()
        for u in back_adj[v]:
            if u in new and u not in can_leave:
                can_leave.add(u); stack.append(u)
    # ... and that can be reached from it
    can_enter = set(k for k in new if any(u in old_of for u in back_adj[k]))
    stack = list(can_enter)
    while stack:
        u = stack.pop()
        for v in links[u]:
            if v in new and v not in can_enter:
                can_enter.add(v); stack.append(v)
    keep = sorted(new & can_leave & can_enter)
    base = len(nodes)
    index = {k: base + i for i, k in enumerate(keep)}
    out_nodes = [[round(c) for c in pos[k]] for k in keep]
    out_links = set()
    for u, vs in links.items():
        for v in vs:
            if u not in index and v not in index:
                continue
            a = index.get(u, old_of.get(u))
            b = index.get(v, old_of.get(v))
            if a is not None and b is not None and a != b:
                out_links.add((a, b))
    samples = [sums[k][3] for k in keep]
    return trim({"nodes": out_nodes, "links": sorted(out_links), "base": base, "samples": samples}, nodes)


def trim(extra: dict, nodes) -> dict:
    """(Dec 8) a link that
    climbs more than a stair does (players on ladders, a cell's old-graph stand-in metres off) goes: Cruise had
    2.6 m climbs over 60 cm. New points then left with no way in or out go too."""
    base, out_nodes, samples0 = extra["base"], extra["nodes"], extra.get("samples") or [0] * len(extra["nodes"])
    allp = list(nodes) + out_nodes

    def walkable(a, b):
        pa, pb = allp[a], allp[b]
        rise = pb[1] - pa[1]
        return rise <= MAX_RISE or rise <= MAX_SLOPE * math.hypot(pb[0] - pa[0], pb[2] - pa[2])
    out_links = {(a, b) for a, b in map(tuple, extra["links"]) if walkable(a, b)}
    while True:
        fwd, bwd = collections.defaultdict(set), collections.defaultdict(set)
        for a, b in out_links:
            fwd[a].add(b); bwd[b].add(a)
        news = {i for ab in out_links for i in ab if i >= base}
        enter = {b for a, b in out_links if a < base and b >= base}
        stack = list(enter)
        while stack:
            u = stack.pop()
            for v in fwd[u]:
                if v >= base and v not in enter:
                    enter.add(v); stack.append(v)
        leave = {a for a, b in out_links if b < base and a >= base}
        stack = list(leave)
        while stack:
            v = stack.pop()
            for u in bwd[v]:
                if u >= base and u not in leave:
                    leave.add(u); stack.append(u)
        ok = news & enter & leave
        kept = {(a, b) for a, b in out_links if (a < base or a in ok) and (b < base or b in ok)}
        if kept == out_links:
            break
        out_links = kept
    used = sorted({i for ab in out_links for i in ab if i >= base})
    renum = {old: base + n for n, old in enumerate(used)}
    return {"nodes": [out_nodes[i - base] for i in used],
            "links": sorted({(renum.get(a, a), renum.get(b, b)) for a, b in out_links}), "base": base,
            "samples": [samples0[i - base] for i in used]}



def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--maps")
    ap.add_argument("--out", default=os.path.join(nf.HERE, "map_nav_extra.json"))
    ap.add_argument("--tracks", help="a pickle of nav_from_replays.tracks() to reuse")
    ap.add_argument("--trim", action="store_true", help="only trim the links of the --out file as it is (Dec 8)")
    a = ap.parse_args()
    if a.trim:
        nav = json.load(open(os.path.join(nf.HERE, "map_nav.json")))
        doc = json.load(open(a.out))
        for m, e in list(doc["maps"].items()):
            n0, l0 = len(e["nodes"]), len(e["links"])
            doc["maps"][m] = trim(e, nav[m]["nodes"])
            print(m, "nodes", n0, "->", len(doc["maps"][m]["nodes"]), "links", l0, "->", len(doc["maps"][m]["links"]))
        json.dump(doc, open(a.out, "w"), separators=(",", ":"))
        return 0
    import repindex
    names = nf.map_names()
    ids = {n: i for i, n in names.items()}
    nav = json.load(open(os.path.join(nf.HERE, "map_nav.json")))
    want = [m for m in (a.maps.split(",") if a.maps else sorted(nav)) if m in ids and m in nav and m not in SKIP_MAPS]
    if a.tracks:
        import pickle
        tr = pickle.load(open(a.tracks, "rb"))
    else:
        tr = nf.tracks([p for p in repindex.files() if nf.map_of(p) in {ids[m] for m in want}])
    out = {"comment": "Path points official players used that map_nav.json lacks (tools/nav_extra_from_replays.py). "
                      "Per map: nodes appended after map_nav.json's (numbered from 'base'), links [a, b] one way "
                      "in either numbering; applied with match setting nav_replay_extra.", "maps": {}}
    for m in want:
        e = extra_for(nav[m], tr.get(ids[m], []))
        if e["nodes"]:
            out["maps"][m] = e
        print(m, "old", len(nav[m]["nodes"]), "added", len(e["nodes"]), "links", len(e["links"]))
    json.dump(out, open(a.out, "w"), separators=(",", ":"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
