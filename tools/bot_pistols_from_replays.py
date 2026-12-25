#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-only
"""Build sightline_dev/bot_pistols.json: the pistols official players carried as their secondary (weapon slot 1 of
their AddPlayer block in the official recordings), with the skin (item) and attachments they had on it, and how
many distinct players carried that exact gun. Only the game's semi-automatic pistols with a shop item
(login_flow._semi_auto_pistol, _gun_ref), never a mode-given gun (item 0xFFFF). No account or name is kept.
Bots draw from it in the pistol modes with match setting "bot_pistols" (login_flow._class_pool).

    python3 tools/bot_pistols_from_replays.py [--write] [rep paths...]      (no paths: every indexed recording)
"""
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
sys.path.insert(0, ROOT)

import protocol_diff as pd  # noqa: E402
from sightline_dev import login_flow as lf  # noqa: E402

OUT = os.path.join(ROOT, "sightline_dev", "bot_pistols.json")


def census(paths) -> collections.Counter:
    seen, out = set(), collections.Counter()
    for m in pd.official_matches(paths):
        for _t, d, op, pl in m["msgs"]:
            if d != "S" or op != 0xAF:
                continue
            try:
                ent = lf._parse_add_player(pl)
                acct = struct.unpack_from("<I", pl, 1)[0]
                blk, _end = lf.parse_loadout_block(pl, ent + 4)
            except Exception:
                continue
            w = blk["weapons"][1] if len(blk["weapons"]) > 1 else None
            if not w or not w[0] or w[0][1] == 0xFFFF:
                continue
            gun, item = int(w[0][0]), int(w[0][1])
            if not lf._semi_auto_pistol(gun) or lf._gun_ref(gun) is None:
                continue
            parts = tuple((int(p[0]), int(p[1])) if p else None for p in (w[2] or []))[:5]
            parts += (None,) * (5 - len(parts))
            key = (acct, gun, item, parts)          # one player counts once per exact gun
            if key in seen:
                continue
            seen.add(key)
            out[(gun, item, parts)] += 1
    return out


def rows(counts: collections.Counter) -> list:
    return [{"gun": g, "item": i, "parts": [list(p) if p else None for p in parts], "n": n}
            for (g, i, parts), n in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0][0], kv[0][1]))]


def main(argv) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--write", action="store_true")
    ap.add_argument("paths", nargs="*")
    a = ap.parse_args(argv)
    paths = a.paths
    if not paths:
        import repindex
        paths = repindex.files()
    data = {"comment": "Semi-automatic pistols official players carried as their secondary, with their skin (item) and "
                       "attachments [base, item] (AddPlayer blocks of the official recordings; "
                       "tools/bot_pistols_from_replays.py), n = distinct players seen with it. Bots draw from these in "
                       "the pistol modes with match setting bot_pistols. No account or name is kept.",
            "classes": rows(census(paths))}
    n = sum(r["n"] for r in data["classes"])
    print(f"{len(data['classes'])} pistols from {n} players; guns:",
          dict(collections.Counter(r["gun"] for r in data["classes"])))
    if a.write:
        with open(OUT, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=1)
            fh.write("\n")
        print("wrote", OUT)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
