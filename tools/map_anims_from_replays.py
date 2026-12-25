# SPDX-License-Identifier: AGPL-3.0-only
"""Build sightline_dev/map_anims.json from the official recordings
(AllAnimationInfo cb; see sightline_dev/map_anims.py).

    python3 -I tools/map_anims_from_replays.py [recordings per map, default 10]

1. per map, up to N recordings that saw a round start (the all-0 cb, else
   98 main_start_trg): each object's (ms from the start, value);
2. per object, its rate (frames/s) and loop (lin / wrap L / ping L / const)
   from consecutive values ~10 s apart (robust to the official clock's
   ~0.25 % drift), then the first 40 s checked against a start at 0;
3. kept: 95 %+ of the pairs and 70 %+ of the start fit; L rounded to whole
   frames from 50 up.
The message: cb, then per object u64 id, u8 kind (1: f32 time), value.
"""
import collections
import json
import math
import os
import struct
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import protocol_diff  # noqa: E402
import repindex  # noqa: E402

PER_MAP = int(sys.argv[1]) if len(sys.argv) > 1 else 10
OUT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "sightline_dev", "map_anims.json")

# ---- 1. collect
db = repindex.load()["files"]
bymap = collections.defaultdict(list)
for p in repindex.files(op=0xcb):
    bymap[db[p]["map"]].append(p)
out = {}
for mp, fs in sorted(bymap.items()):
    got = 0
    samples = collections.defaultdict(list)
    for f in fs:
        if got >= PER_MAP:
            break
        recs = list(protocol_diff.rep_records(f))
        def zero(q):
            return len(q) > 13 and all(struct.unpack_from('<f', q, 1 + o + 9)[0] == 0.0 for o in range(0, len(q) - 13, 13))
        starts = [t for k, t, q in recs if k == 0 and q[:1] == b'\xcb' and zero(q)]
        if not starts:
            starts = [t for k, t, q in recs if k == 0 and q[:1] == b'\x98' and b'main_start_trg' in q]
        if not starts:
            continue
        t0, t1 = starts[0], (starts[1] if len(starts) > 1 else 1e18)
        n = 0
        for k, t, q in recs:
            if k != 0 or q[:1] != b'\xcb' or t < t0 - 100 or t > t1 - 100:
                continue
            body = q[1:]
            for o in range(0, len(body) - 12, 13):
                samples[body[o+1:o+9].hex()].append((got, t - t0, struct.unpack_from('<f', body, o+9)[0], body[o]))
            n += 1
        if n:
            got += 1
    out[mp] = {"recs": got, "files": len(fs), "samples": dict(samples)}
    print(mp, len(fs), "recordings with cb,", got, "used,", len(samples), "objects", flush=True)

d = out

# ---- 2. fit
RATES = np.array([1, 2, 3, 4, 5, 6, 8, 10, 12, 15, 20, 24, 25, 30, 40, 45, 50, 60], float)
LS = np.arange(1.0, 9000.0, 0.25)


def tri(x, L):
    m = np.mod(x, 2 * L)
    return np.where(m <= L, m, 2 * L - m)


def pairs(ss):
    by = collections.defaultdict(list)
    for rec, t, v, _ in ss:
        by[rec].append((t / 1000.0, v))
    out = []
    for rec, r in by.items():
        r.sort()
        for (t1, v1), (t2, v2) in zip(r, r[1:]):
            if t1 > 0.5 and 5 < t2 - t1 < 15:
                out.append((t2 - t1, v1, v2))
    return np.array(out) if out else None


def fit(ss):
    p = pairs(ss)
    vals = np.array([v for _, t, v, _ in ss if t > 500])
    if p is None or len(p) < 3:
        return None
    dt, v1, v2 = p[:, 0], p[:, 1], p[:, 2]
    if np.all(np.abs(vals - vals[0]) < 0.01):
        return {"g": "const", "v": float(vals[0]), "pairs": int(len(p)), "ok": 1.0}
    vmax = float(vals.max())
    best = None
    for r in RATES:
        tol = 0.8 + r * 0.02
        step = r * dt
        cands = [(float(np.mean(np.abs(v1 + step - v2) <= tol)), 0, "lin", 0.0)]
        Ls = LS[(LS >= vmax - tol) & (LS <= vmax * 1.25 + 4 * tol + 2)]
        for c in range(0, len(Ls), 3000):
            L = Ls[c:c + 3000][:, None]
            e = np.mod(v1[None, :] + step[None, :] - v2[None, :], L)
            e = np.minimum(e, L - e)
            ok = np.mean(e <= tol, axis=1)
            i = int(np.argmax(ok))
            cands.append((float(ok[i]), 1, "wrap", float(Ls[c + i])))
            up = np.abs(tri(v1[None, :] + step[None, :], L) - v2[None, :])
            down = np.abs(tri(2 * L - v1[None, :] + step[None, :], L) - v2[None, :])
            ok = np.mean(np.minimum(up, down) <= tol, axis=1)
            i = int(np.argmax(ok))
            cands.append((float(ok[i]), 2, "ping", float(Ls[c + i])))
        for ok, cx, g, L in cands:
            key = (round(ok, 2), -cx, -L)
            if best is None or key > best[0]:
                best = (key, {"g": g, "rate": float(r), "L": L, "pairs": int(len(p)), "ok": round(ok, 3), "vmax": round(vmax, 2)})
    return best[1]



out = {}
memo = {}
for mp, m in sorted(d.items()):
    for oid, ss in m["samples"].items():
        key = tuple((r, t, round(v, 3)) for r, t, v, _ in ss)
        if key not in memo:
            memo[key] = fit(ss)
        if memo[key] is not None:
            out.setdefault(mp, {})[oid] = memo[key]

# ---- 3. keep


def tri1(x, L):
    m = x % (2 * L)
    return m if m <= L else 2 * L - m


def model(f, sec):
    x = f["rate"] * sec
    if f["g"] == "wrap":
        return x % f["L"]
    if f["g"] == "ping":
        return tri1(x, f["L"])
    return x


maps, report = {}, []
for mp, objs in sorted(out.items()):
    for oid, f in objs.items():
        ss = d[mp]["samples"][oid]
        first = {s[3] for s in ss}
        kind = int(oid[-2:], 16)
        if len(first) != 1 or kind != 1:
            report.append((mp, oid, "skip kind %d" % kind))
            continue
        oid_true = "%02x" % first.pop() + oid[:14]
        hits = []
        if f["g"] != "const":
            for _, t, v, _ in ss:
                sec = t / 1000.0
                if not 0.5 < sec < 41:
                    continue
                tol = 1.0 + f["rate"] * (0.03 + 0.004 * sec)       # the official clock drifted ~0.25 %
                e = abs(model(f, sec) - v)
                if f["g"] == "wrap":
                    e = min(e, abs(f["L"] - e))
                hits.append(e <= tol)
        ok_phase = (sum(hits) / len(hits)) if hits else (1.0 if f["g"] == "const" else 0.0)
        keep = f["ok"] >= 0.95 and ok_phase >= 0.7
        report.append((mp, oid_true, f["g"], f.get("rate"), f.get("L"), f["ok"], round(ok_phase, 2), len(hits), keep))
        if keep:
            row = {"id": oid_true, "g": f["g"]}
            if f["g"] == "const":
                row["v"] = round(f["v"], 3)
            else:
                row.update(rate=f["rate"], L=float(math.floor(f["L"] + 0.5)) if f["L"] >= 50 else f["L"])
            maps.setdefault(str(int(mp[3:])), []).append(row)
json.dump({"maps": maps, "note": "AllAnimationInfo cb: each map's animated objects whose time, in the official recordings, ran on a clock from the round start: time = g(rate x seconds), g lin / wrap(L) / ping(L) / const. Made by tools/map_anims_from_replays.py (consecutive values ~10 s apart, then the first 40 s for the start)."},
          open(OUT, 'w'), indent=1)
for r in report:
    print("OUT", *r)
print("kept", {m: len(v) for m, v in maps.items()}, sum(len(v) for v in maps.values()))
