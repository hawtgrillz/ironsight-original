# SPDX-License-Identifier: AGPL-3.0-only
"""Build map_zones.json: the map's walk-through triggers (doors that open when
someone comes near: Biolab t_d1 / t_d3, Ironwork iw_dr_01..06), per map.

  python3 tools/map_zones_from_replays.py REPLAY_LIST OUT.json

The official server sent 98 <name>_enter when the first character walked into
a door's trigger volume and 98 <name>_leave when the last one walked out (the
two strictly alternate per door; nobody presses anything). For every such
event the position of the character it names (from the C7 states the recorder
got, at most STALE_MS old) is collected; the box that holds the most enter
points and the fewest leave points is the zone. The first event of each kind
is the payload template.
"""
import collections
import json
import os
import statistics
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import protocol_diff as pd          # noqa: E402
import nav_from_replays as nv       # noqa: E402

STALE_MS = 400
OUTLIER_CM = 900          # points farther than this from the median are stale or mapped wrong
MIN_EVENTS = 20
STEP = 10


def _af_entity(p):
    at = 5
    at += 1 + p[at]
    at += 1 + p[at]
    flag = p[at]
    at += 1
    if flag == 1:
        at += 1 + p[at]
        at += 1 + p[at]
    return struct.unpack_from("<I", p, at)[0]


def collect(listing):
    pts = collections.defaultdict(lambda: {"enter": [], "leave": []})
    tpl = {}
    for path in open(listing).read().split():
        mp = nv.map_of(path)
        if mp is None:
            continue
        for m in pd.official_matches([path]):
            ent_of, pos = {}, {}
            for t, d, op, p in m["msgs"]:
                if d != "S":
                    continue
                if op == 0xAF and len(p) > 10:
                    try:
                        ent_of[struct.unpack_from("<I", p, 1)[0]] = _af_entity(p)
                    except Exception:
                        pass
                elif op == 0xBD and len(p) >= 10:
                    old, _f, new = struct.unpack_from("<IBI", p, 1)
                    for k, v in list(ent_of.items()):
                        if v == old:
                            ent_of[k] = new
                elif op == 0xC7:
                    for fl, ent, _st, e in pd.c7_entries(p):
                        if fl & 2 and len(e) >= 21:
                            mf = struct.unpack_from("<I", e, 7)[0]
                            if (mf & 0xFFFF) == 0x0300 and mf >> 24:
                                pos.pop(ent, None)
                                continue
                            pos[ent] = (t, struct.unpack_from("<3h", e, 15))
                elif op == 0x98 and len(p) > 2:
                    name = p[2:2 + p[1]].decode("latin1", "replace")
                    for kind in ("enter", "leave"):
                        if name.endswith("_" + kind):
                            door = name[:-len(kind) - 1]
                            body = p[2 + p[1]:]
                            if len(body) < 22:
                                continue
                            tpl.setdefault((mp, door, kind), p.hex())
                            e = ent_of.get(struct.unpack_from("<I", body, 0)[0])
                            if e in pos and t - pos[e][0] <= STALE_MS:
                                pts[(mp, door)][kind].append(pos[e][1])
    return pts, tpl


def _score(box, enter, leave):
    x0, x1, z0, z1 = box
    inside = lambda q: x0 <= q[0] <= x1 and z0 <= q[2] <= z1
    return (sum(map(inside, enter)) / len(enter)
            + sum(not inside(q) for q in leave) / max(len(leave), 1))


def fit(enter, leave):
    mx = statistics.median(q[0] for q in enter)
    mz = statistics.median(q[2] for q in enter)
    near = lambda q: abs(q[0] - mx) <= OUTLIER_CM and abs(q[2] - mz) <= OUTLIER_CM
    enter = [q for q in enter if near(q)]
    leave = [q for q in leave if near(q)]
    xs = sorted(q[0] for q in enter)
    zs = sorted(q[2] for q in enter)
    pct = lambda a, f: a[int(f * (len(a) - 1))]
    box = [pct(xs, .05), pct(xs, .95), pct(zs, .05), pct(zs, .95)]
    best = _score(box, enter, leave)
    for _round in range(4):
        for i in range(4):
            for shift in range(-200, 201, STEP):
                b = list(box)
                b[i] += shift
                if b[0] >= b[1] or b[2] >= b[3]:
                    continue
                s = _score(b, enter, leave)
                if s > best + 1e-9:
                    best, box = s, b
    ys = sorted(q[1] for q in enter)
    return {
        "box": [int(box[0]), int(box[1]), int(pct(ys, .02)) - 80, int(pct(ys, .98)) + 160,
                int(box[2]), int(box[3])],
        "fit": round(best / 2, 3),
        "points": [len(enter), len(leave)],
    }


def main(listing, out_path):
    pts, tpl = collect(listing)
    out = {}
    for (mp, door), v in sorted(pts.items()):
        if len(v["enter"]) < MIN_EVENTS or (mp, door, "leave") not in tpl:
            continue
        z = fit(v["enter"], v["leave"])
        z["enter"] = tpl[(mp, door, "enter")]
        z["leave"] = tpl[(mp, door, "leave")]
        out.setdefault(str(mp), {})[door] = z
        print(mp, door, z["box"], "fit", z["fit"], "points", z["points"])
    with open(out_path, "w", encoding="utf-8") as fh:
        json.dump(out, fh, indent=1, sort_keys=True)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
