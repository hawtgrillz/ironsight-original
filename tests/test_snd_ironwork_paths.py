# SPDX-License-Identifier: AGPL-3.0-only
"""Search and Destroy (and Massive S&D, the same data) on Ironwork for the bots (Dec 17: the 100%
list's). With the main servers' path settings (the
original copy's) and our code's defaults: the bomb, both plant spots and both sides' starts are on one connected path
network, and each spot is within the bots' plant radius of a path point."""
import json
import math
from pathlib import Path
import struct
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import bots, snd  # noqa: E402
from sightline_dev import login_flow as lf  # noqa: E402

ROOT = Path(__file__).resolve().parents[1] / "sightline_dev"
ORIGINAL = json.loads((ROOT / "original_settings.json").read_text()) if (ROOT / "original_settings.json").exists() else {}


@unittest.skipUnless((ROOT / "map_nav.json").exists() and (ROOT / "map_sight" / "ironwork.bin").exists(), "no data")
class IronworkSndPaths(unittest.TestCase):
    def tearDown(self):
        lf._NAV_MERGED.clear()
        bots.set_nav(None)
        bots._STATE["climbs"] = None
        bots._STATE["map_name"] = None
        bots.set_extras({})

    def load(self, settings):
        s = dict(settings, nav_prune_cache=False)
        lf._NAV_MERGED.clear()
        with mock.patch.object(lf, "match_settings", lambda: s):
            bots.set_extras(s)
            bots.set_nav(lf.map_nav("ironwork"))
            bots._STATE["climbs"] = lf.map_climbs("ironwork")
            bots._STATE["map_name"] = "ironwork"
            bots.set_sight("ironwork")
        return bots._NAV["nodes"], bots._NAV["edges"]

    def test_everything_on_one_network(self):
        m = snd.SND_MAPS["1008"]
        spots = {"bomb": list(struct.unpack_from("<3h", bytes.fromhex(m["bomb"]), 0)),
                 "a": m["sites"]["a"], "b": m["sites"]["b"]}
        for side in "01":
            for team in "01":
                for i, p in enumerate(m["spawns"][side][team]):
                    spots[f"start {side}{team}{i}"] = p
        for label, settings in (("original", ORIGINAL), ("ours", {})):
            with self.subTest(settings=label):
                nodes, edges = self.load(settings)

                def near(p):
                    return min(range(len(nodes)), key=lambda i: math.dist(nodes[i][:3], p))
                start = near(m["spawns"]["0"]["0"][0])
                seen, todo = {start}, [start]
                while todo:
                    u = todo.pop()
                    for v in edges[u]:
                        if v not in seen:
                            seen.add(v)
                            todo.append(v)
                for name, p in spots.items():
                    i = near(p)
                    self.assertIn(i, seen, name)
                    self.assertLessEqual(math.dist(nodes[i][:3], p), snd.BOT_PLANT_RADIUS, name)


if __name__ == "__main__":
    unittest.main()
