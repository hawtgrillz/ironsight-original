#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-only
"""Bots' looks from the official players (sightline_dev/bot_looks.json).

    python3 tools/bot_looks_from_replays.py [--write]

A player's suggestion (Nov 6): bots all wore the
customizable male of the one recording they are built on, in three outfits.
Every official player's AddPlayer af carries their loadout block: the
character (u16 base, u16 item) and its ten gear slots (the customizable
characters' clothes; the fixed characters have none). One look per player
(account) and recording; the same look counted once per player. Both teams
wore every character, so a look isn't tied to a team. Written as
[[char base, char item], [[base, item] or null x 10], weight]."""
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
import repindex  # noqa: E402
from sightline_dev import login_flow as lf  # noqa: E402

OUT = os.path.join(ROOT, "sightline_dev", "bot_looks.json")


def looks(paths):
    seen, out = set(), collections.Counter()
    for m in pd.official_matches(paths):
        for _t, d, op, pl in m["msgs"]:
            if d != "S" or op != 0xAF:
                continue
            try:
                ent = lf._parse_add_player(pl)
                acct = struct.unpack_from("<I", pl, 1)[0]
                blk, _end = lf.parse_loadout_block(pl, ent + 4)    # the block: its first byte is the team
            except Exception:
                continue
            ch = blk.get("char")
            if not ch:
                continue
            look = ((ch[0], ch[1]), tuple((g[0], g[1]) if g else None for g in blk.get("gear") or []))
            if len(look[1]) != 10 or (acct, look) in seen:
                continue
            seen.add((acct, look))
            out[look] += 1
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--write", action="store_true")
    args = ap.parse_args()
    found = looks(repindex.files())
    chars = collections.Counter()
    for (ch, _gear), n in found.items():
        chars[ch] += n
    print(len(found), "looks,", sum(found.values()), "players;", len(chars), "characters:", chars.most_common(8))
    if args.write:
        rows = [[list(ch), [list(g) if g else None for g in gear], n] for (ch, gear), n in found.most_common()]
        with open(OUT, "w", encoding="utf-8") as fh:
            json.dump({"comment": __doc__.split("\n\n")[0].strip() + " See tools/bot_looks_from_replays.py.",
                       "looks": rows}, fh)
            fh.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
