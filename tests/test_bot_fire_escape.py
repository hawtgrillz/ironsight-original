# SPDX-License-Identifier: AGPL-3.0-only
"""Nov 29 (a player: bots don't move out of an Incendiary's fire; the owner's pick, every server): a lit fire is a
danger to bots (bots._danger_fn): one standing in it runs out (_escape_hazard), one walking at it waits."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sightline_dev import bots  # noqa: E402


class FireEscape(unittest.TestCase):
    def setUp(self):
        saved_nav = dict(bots._NAV)
        keys = ("sight3d", "danger_hook", "live_at", "finished", "paused", "hazard_escape", "fire_escape")
        saved = {k: (k in bots._STATE, bots._STATE.get(k)) for k in keys}
        saved_fires = dict(bots._FIRES)

        def restore():
            bots._NAV.clear(); bots._NAV.update(saved_nav)
            for k, (had, v) in saved.items():
                if had:
                    bots._STATE[k] = v
                else:
                    bots._STATE.pop(k, None)
            bots._FIRES.clear(); bots._FIRES.update(saved_fires)
        self.addCleanup(restore)
        bots._NAV.clear()
        bots._NAV.update({"nodes": [[0.0, 0.0, 0.0], [300.0, 0.0, 0.0], [560.0, 0.0, 0.0], [0.0, 400.0, 0.0]],
                          "edges": [[1], [0, 2], [1], []]})
        bots._STATE.update(sight3d=None, danger_hook=None, live_at=0.0, finished=False, paused=False,
                           hazard_escape=True, fire_escape=True)
        bots._FIRES.clear()
        bots._FIRES[900001] = {"thrower": 1, "weapon": 236, "t": 0.0, "lit": 999.0, "at": (0.0, 0.0, 0.0)}

    def test_runs_out_of_a_lit_fire(self):
        bot = {"pos": [50.0, 0.0, 0.0], "path": [], "last": 1000.0, "yaw": 0, "hp": 100}
        self.assertTrue(bots._escape_hazard(bot, 1000.2))
        self.assertEqual(bot["escape"], 2)                   # the nearest point out of it
        for k in range(20):
            bots._escape_hazard(bot, 1000.4 + 0.2 * k)
        self.assertGreater(bot["pos"][0], 450.0)

    def test_fire_far_above_or_not_lit_is_no_danger(self):
        self.assertFalse(bots._in_fire((0.0, 400.0, 0.0)))
        bots._FIRES[900001]["lit"] = None
        self.assertIsNone(bots._danger_fn())

    def test_waits_at_the_edge(self):
        bot = {"pos": [800.0, 0.0, 0.0], "path": [1], "hp": 100}
        self.assertFalse(bots._danger_ahead(bot, [800.0, 0.0, 0.0], bots._NAV["nodes"]))   # 2.5 m ahead: still clear
        self.assertTrue(bots._danger_ahead(bot, [650.0, 0.0, 0.0], bots._NAV["nodes"]))

    def test_the_setting(self):
        bots._STATE["fire_escape"] = False
        self.assertIsNone(bots._danger_fn())
        bot = {"pos": [50.0, 0.0, 0.0], "path": [], "last": 1000.0, "yaw": 0, "hp": 100}
        self.assertFalse(bots._escape_hazard(bot, 1000.2))


if __name__ == "__main__":
    unittest.main()
