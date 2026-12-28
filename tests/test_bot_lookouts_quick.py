# SPDX-License-Identifier: AGPL-3.0-only
"""The lookouts of every map, worked out the quick way, are the same as the plain way (Dec 27, a server's log: the
first bot to look for one held the whole match up for half a second to a second)."""

from __future__ import annotations

import json
import math
from pathlib import Path
import random
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sightline_dev import bots  # noqa: E402

SD = Path(__file__).resolve().parent.parent / "sightline_dev"


def plain(nodes, heat):
    """As the text above LOOKOUT_SHARE says it: every point's neighbours, their median height."""
    hs = [heat.get(bots.nav_cell(n), 0) for n in nodes]
    floor = max(sorted(hs)[len(hs) // 2], 1)
    out = []
    for i, n in enumerate(nodes):
        if hs[i] < floor:
            continue
        near = sorted(m[1] for m in nodes if abs(m[0] - n[0]) < 3001 and math.hypot(m[0] - n[0], m[2] - n[2]) < 3000.0)
        if len(near) >= 10 and n[1] >= near[len(near) // 2] + 300.0:
            out.append(i)
    return out


class Quick(unittest.TestCase):
    def test_every_map_the_same(self):
        with open(SD / "map_nav.json", encoding="utf-8") as fh:
            navs = json.load(fh)
        with open(SD / "map_heat.json", encoding="utf-8") as fh:
            heats = json.load(fh)["maps"]
        seen = found = 0
        for name, heat in heats.items():
            nodes = (navs.get(name) or {}).get("nodes") if isinstance(navs.get(name), dict) else None
            if not nodes:
                continue
            heat = {tuple(int(v) for v in k.split(",")): n for k, n in heat.items()}
            got = bots._find_lookouts(nodes, heat)
            self.assertEqual(got, plain(nodes, heat), name)
            seen, found = seen + 1, found + len(got)
        self.assertGreater(seen, 5)
        self.assertGreater(found, 100)

    def test_edges(self):
        """Heights exactly LOOKOUT_RISE apart, half and half, fewer than ten around, below zero."""
        rng = random.Random(5)
        for size in (900, 4000, 20000):
            for _ in range(60):
                nodes = [[rng.randrange(-size, size), rng.choice((-300, 0, 0, 300, 300.0, 600)), rng.randrange(-size, size)]
                         for _ in range(rng.randrange(20, 60))]
                heat = {bots.nav_cell(n): rng.randrange(3) for n in nodes}
                self.assertEqual(bots._find_lookouts(nodes, heat), plain(nodes, heat))

    def test_nothing_known(self):
        self.assertEqual(bots._find_lookouts([[0, 0, 0]] * 30, None), [])
        self.assertEqual(bots._find_lookouts([[0, 0, 0]] * 5, {(0, 0, 0): 3}), [])


if __name__ == "__main__":
    unittest.main()
