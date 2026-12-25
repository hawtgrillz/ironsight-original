#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-only
"""Dam's crane platforms and Titan's launch tower: the path cells players stand
on only at some points of a moving part's cycle (sightline_dev/crane_cells.json,
hazards.crane_blocked_links).

    python3 tools/crane_cells_from_replays.py [--write]

Dam's two cranes swing their platforms between the catwalks by the gate
every ~22 s (map_ambient: run_ani_sw_crane1ama1 / crane2ama2, both at once,
the u8 at body+21 the direction: 0 and 1 in turn). The bots' paths (official
players' steps, tools/nav_from_replays.py) run over both places a platform
parks, as if it were always there: when the crane had swung it away the bots
still walked across where it parks (Nov 5). The cycle's phase is the time since the last run, plus half the
period when that run's direction was 1 (MAPS); BIN-second bins. A cell
(CELL cm cube: x, feet y and z, each // CELL) is a platform cell when its
distinct visits (one per recording and run) leave a run of empty bins at
least MIN_EMPTY long that uniform visits would leave with odds under
MAX_ODDS; those empty bins are the cell's closed bins. Uses the replay index
(tools/repindex.py)."""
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

OUT = os.path.join(ROOT, "sightline_dev", "crane_cells.json")
# map -> its cycle: the event that starts it, where its direction byte is (or
# None: one way only), the cycle's length (both directions), and the area
# looked at (x, z centre and radius cm; None: the whole map)
MAPS = {
    "1009": {"run": b"run_ani_sw_crane1ama1", "dir_at": 21, "period": 44.0, "near": None},
    # Titan (Nov 5): the launch tower's animation (run_ani_t_m01ma1, every
    # 73.35 s from the round start, the rocket going up ~41 s in); around it
    # also the rocket's blast (hazards 1001), which official players kept
    # clear of while it was due
    "1001": {"run": b"run_ani_t_m01ma1", "dir_at": None, "period": 73.35, "near": ((-925.0, -410.0), 2500.0)},
}
BIN = 2.0
CELL = 100
MIN_EMPTY = 4
MAX_ODDS = 1e-5


def visits(paths, cfg):
    """cell -> bin -> set of (recording, run) seen there."""
    out = collections.defaultdict(lambda: collections.defaultdict(set))
    rec = 0
    run_name, dir_at, period = cfg["run"], cfg["dir_at"], cfg["period"]
    span = period / 2 if dir_at is not None else period
    nbins = int(math.ceil(period / BIN))
    for m in pd.official_matches(paths):
        runs = []
        for t, d, op, pl in m["msgs"]:
            if d == "S" and op == 0x98 and len(pl) > 2 and pl[2:2 + pl[1]] == run_name:
                body = pl[2 + pl[1]:]
                if dir_at is None:
                    runs.append((t, 0))
                elif len(body) > dir_at:
                    runs.append((t, body[dir_at]))
        if not runs:
            continue
        rec += 1
        k = 0
        for t, d, op, pl in m["msgs"]:
            if op != 0xC7 or d != "S":
                continue
            while k + 1 < len(runs) and runs[k + 1][0] <= t:
                k += 1
            if runs[k][0] > t:
                continue
            dt = (t - runs[k][0]) / 1000.0
            if dt >= span:
                continue
            b = int((dt + (span if runs[k][1] else 0.0)) // BIN) % nbins
            for fl, _ent, _st, e in pd.c7_entries(pl):
                if not fl & 2 or len(e) < 21:
                    continue
                mf = struct.unpack_from("<I", e, 7)[0]
                if (mf & 0xFFFF) == 0x0300 and mf >> 24:
                    continue                      # a body
                x, y, z = struct.unpack_from("<3h", e, 15)
                if cfg["near"] and math.hypot(x - cfg["near"][0][0], z - cfg["near"][0][1]) > cfg["near"][1]:
                    continue
                out[(x // CELL, y // CELL, z // CELL)][b].add((rec, k))
    return out, rec


def closed_bins(per_bin, nbins: int) -> list:
    """The cell's long empty run of bins, if visits spread evenly would
    hardly ever leave one that long; else []."""
    NBINS = nbins
    seen = [len(per_bin.get(b, ())) for b in range(NBINS)]
    n = len(set().union(*per_bin.values())) if per_bin else 0
    if n == 0 or all(seen):
        return []
    # the longest run of empty bins, going round the cycle
    best = []
    order = list(range(NBINS)) * 2
    run: list = []
    for b in order:
        if seen[b] == 0:
            run.append(b)
            if len(run) > len(best) and len(run) <= NBINS:
                best = list(run)
        else:
            run = []
    k = len(set(best))
    if k < MIN_EMPTY:
        return []
    odds = math.exp(n * math.log(1.0 - k / NBINS)) if k < NBINS else 0.0
    return sorted(set(best)) if odds < MAX_ODDS else []


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--write", action="store_true")
    args = ap.parse_args()
    maps = {}
    for mp, cfg in MAPS.items():
        paths = repindex.files(map="map0" + mp)
        v, rec = visits(paths, cfg)
        nbins = int(math.ceil(cfg["period"] / BIN))
        cells = []
        for key, per_bin in sorted(v.items()):
            shut = closed_bins(per_bin, nbins)
            if shut:
                cells.append([*key, shut])
        print(mp, len(paths), "recordings,", rec, "with the cycle;", len(cells), "cells")
        maps[mp] = {"run": cfg["run"].decode(), "dir_at": cfg["dir_at"], "period": cfg["period"], "bin": BIN,
                    "cell": CELL, "cells": cells}
    if args.write:
        data = {"comment": __doc__.split("\n\n")[0].strip() + " See tools/crane_cells_from_replays.py.",
                "maps": maps}
        with open(OUT, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=1)
            fh.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
