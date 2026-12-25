#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-only
"""Oceanfront's deck: the path cells players stand on only once the ship is
there (sightline_dev/ship_decks.json, hazards.ship_blocked_links).

    python3 tools/ship_deck_from_replays.py [--write]

The ship comes up the canal in the first 70 s of a round (hazards.SHIPS,
tools/oceanfront_ship.py) and docks; its deck is level with the quays, so
the bots' paths (official players' steps, tools/nav_from_replays.py) run
across it as if it were always there, and before it docks the bots walked
on the water where it would be and the hull came through them (Nov 7). A cell (CELL cm square, feet between Y_LO and Y_HI, in the
canal: X_RANGE, Z_RANGE) is deck when official players stood in it at least
MIN_AFTER times after the ship docked (from 75 s) and at most 1 in RATIO of
that before it came into the map (the first 35 s). Uses the replay index
(tools/repindex.py)."""
from __future__ import annotations

import argparse
import collections
import json
import os
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)

import protocol_diff as pd  # noqa: E402
import repindex  # noqa: E402

OUT = os.path.join(ROOT, "sightline_dev", "ship_decks.json")
START = b"run_ani_start_ani2ma1"
CELL = 200
Y_LO, Y_HI = 300, 700
X_RANGE = (-3000, 1800)
Z_RANGE = (-1000, 200)
MIN_AFTER = 20
RATIO = 200
BEFORE_S, AFTER_S = 35.0, 75.0


def counts(paths):
    pre, post = collections.Counter(), collections.Counter()
    for m in pd.official_matches(paths):
        starts = [t for t, d, op, pl in m["msgs"] if d == "S" and op == 0x98 and START in pl]
        if not starts:
            continue
        for t, d, op, pl in m["msgs"]:
            if op != 0xC7 or d != "S":
                continue
            s0 = max((s for s in starts if s <= t), default=None)
            if s0 is None:
                continue
            ts = (t - s0) / 1000.0
            if BEFORE_S <= ts < AFTER_S:
                continue
            for fl, _ent, _st, e in pd.c7_entries(pl):
                if not fl & 2 or len(e) < 21:
                    continue
                mf = struct.unpack_from("<I", e, 7)[0]
                if (mf & 0xFFFF) == 0x0300 and mf >> 24:
                    continue                      # a body
                x, y, z = struct.unpack_from("<3h", e, 15)
                if not (X_RANGE[0] <= x < X_RANGE[1] and Z_RANGE[0] <= z < Z_RANGE[1] and Y_LO <= y <= Y_HI):
                    continue
                (pre if ts < BEFORE_S else post)[(x // CELL, z // CELL)] += 1
    return pre, post


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--write", action="store_true")
    args = ap.parse_args()
    paths = repindex.files(map="map01007")
    pre, post = counts(paths)
    cells = sorted(k for k, n in post.items() if n >= MIN_AFTER and pre[k] <= max(1, n // RATIO))
    print(len(paths), "recordings;", len(cells), "deck cells")
    if args.write:
        try:
            with open(OUT, encoding="utf-8") as fh:
                old = json.load(fh)["maps"]["1007"]
        except (OSError, ValueError, KeyError):
            old = {}
        data = {"comment": __doc__.split("\n\n")[0].strip() + " See tools/ship_deck_from_replays.py.",
                "maps": {"1007": {"cell": CELL, "y": [Y_LO, Y_HI], "cells": [list(c) for c in cells]}}}
        # the gangways and the middle bridge (tools/ocean_walkways_from_replays.py) stay
        for k in ("walkways", "bridges"):
            if k in old:
                data["maps"]["1007"][k] = old[k]
        with open(OUT, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=1)
            fh.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
