# SPDX-License-Identifier: AGPL-3.0-only
"""Bot navigation from where real players walked in official replays.

  python3 tools/nav_from_replays.py --check REPS...          coverage of the current nav per map
  python3 tools/nav_from_replays.py --build paloo --out F REPS...   a graph for one map

Every official C7 state is a point a player stood on. Consecutive states of
the same character less than STEP_MAX apart are a walkable line between two
points. Points are binned into CELL x CELL x Y_CELL cells (a node each, at
the average position); two nodes are linked when a player walked from one to
the other. Isolated scraps are dropped (only the largest connected part is
kept)."""
from __future__ import annotations

import argparse
import collections
import json
import math
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import protocol_diff as pd  # noqa: E402

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HERE = next((d for d in (os.path.join(_ROOT, "sightline_dev"), os.path.join(_ROOT, "server", "sightline_dev"))
             if os.path.isdir(d)), os.path.join(_ROOT, "sightline_dev"))
CELL = 200.0
Y_CELL = 150.0
STEP_MAX = 250.0


def map_of(path: str):
    try:
        with open(path, "rb") as fh:
            b = fh.read(512)
        n = struct.unpack_from("<I", b, 24)[0]
        name = b[28:28 + n].decode("ascii", "replace")
        return int(name[-4:]) if name.startswith("map0") else None
    except (OSError, struct.error, ValueError):
        return None


def map_names() -> dict:
    import re
    src = open(os.path.join(HERE, "login_flow.py"), encoding="utf-8").read()
    m = re.search(r"PVP_MAPS\s*=\s*\{(.*?)\}", src, re.S)
    pv = dict(re.findall(r'"(\w+)":\s*(\d+)', m.group(1)))
    skip = {"gasstation", "cloud9", "biolab", "bio_lab", "discovery"}
    return {int(i): n for n, i in pv.items() if n not in skip}


def tracks(paths):
    """{map id: [list of (x, y, z) runs]}"""
    out = collections.defaultdict(list)
    for p in paths:
        mid = map_of(p)
        if mid is None:
            continue
        for m in pd.official_matches([p]):
            last = {}
            for t, d, op, pl in m["msgs"]:
                if op != 0xC7 or d != "S":
                    continue
                for fl, ent, st, e in pd.c7_entries(pl):
                    if not fl & 2 or len(e) >= 0 and len(e) < 21:
                        continue
                    mf = struct.unpack_from("<I", e, 7)[0]
                    if (mf & 0xFFFF) == 0x0300 and mf >> 24:
                        last.pop(ent, None)      # a dead body
                        continue
                    pos = struct.unpack_from("<3h", e, 15)
                    run = last.get(ent)
                    if run is not None and math.dist(run[-1], pos) <= STEP_MAX:
                        if run[-1] != pos:
                            run.append(pos)
                    else:
                        run = [pos]
                        out[mid].append(run)
                        last[ent] = run
    return out


def key(p):
    return (int(p[0] // CELL), int(p[1] // Y_CELL), int(p[2] // CELL))


def build(runs):
    sums = collections.defaultdict(lambda: [0.0, 0.0, 0.0, 0])
    links = collections.defaultdict(set)
    for run in runs:
        prev, prev_y = None, 0
        for p in run:
            k = key(p)
            s = sums[k]
            s[0] += p[0]; s[1] += p[1]; s[2] += p[2]; s[3] += 1
            if prev is not None and prev != k:
                links[prev].add(k)
                # a drop someone jumped down is one way; level ground and
                # slopes both ways
                if abs(p[1] - prev_y) < 60:
                    links[k].add(prev)
            prev, prev_y = k, p[1]
    # keep nodes seen at least twice, then the largest connected part
    back = collections.defaultdict(set)
    for u, vs in links.items():
        for v in vs:
            back[v].add(u)
    keys = [k for k, s in sums.items() if s[3] >= 2]
    ok = set(keys)
    seen, best = set(), []
    for k in keys:
        if k in seen:
            continue
        comp, stack = [], [k]
        seen.add(k)
        while stack:
            u = stack.pop()
            comp.append(u)
            for v in links[u] | back[u]:
                if v in ok and v not in seen:
                    seen.add(v)
                    stack.append(v)
        if len(comp) > len(best):
            best = comp
    index = {k: i for i, k in enumerate(best)}
    nodes = [[round(sums[k][0] / sums[k][3]), round(sums[k][1] / sums[k][3]), round(sums[k][2] / sums[k][3])]
             for k in best]
    edges = [sorted(index[v] for v in links[k] if v in index) for k in best]
    return {"nodes": nodes, "edges": edges, "source": "official replay tracks"}


def coverage(nav, runs, sample=4000):
    pts = [p for r in runs for p in r]
    if not pts or not nav:
        return None
    step = max(1, len(pts) // sample)
    nodes = nav["nodes"]
    far = 0
    for p in pts[::step]:
        d = min(math.hypot(n[0] - p[0], n[2] - p[2]) + 2 * abs(n[1] - p[1]) for n in nodes)
        far += d > 500
    return far / len(pts[::step])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--build")
    ap.add_argument("--out")
    ap.add_argument("reps", nargs="+")
    a = ap.parse_args()
    names = map_names()
    tr = tracks(a.reps)
    nav = json.load(open(os.path.join(HERE, "map_nav.json")))
    if a.check:
        for mid, runs in sorted(tr.items()):
            name = names.get(mid)
            cov = coverage(nav.get(name), runs)
            print(mid, name, "runs", len(runs), "points", sum(len(r) for r in runs),
                  "nav nodes", len((nav.get(name) or {}).get("nodes", [])),
                  "replay points >5 m from nav: %s" % (f"{cov:.0%}" if cov is not None else "-"))
    if a.build:
        mid = next(i for i, n in names.items() if n == a.build)
        g = build(tr.get(mid, []))
        print(a.build, "nodes", len(g["nodes"]), "coverage of its own tracks",
              f"{coverage(g, tr.get(mid, [])):.0%}")
        json.dump(g, open(a.out, "w"))


if __name__ == "__main__":
    main()
