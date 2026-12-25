# SPDX-License-Identifier: AGPL-3.0-only
"""Missions (Nov 28): an NPC the
bots' cap left out isn't counted as alive, and one gone without a death leaves its wave."""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import bots, login_flow as lf, mission  # noqa: E402


class Stuck(unittest.TestCase):
    def setUp(self):
        saved = dict(lf._MISSION)
        self.addCleanup(lambda: (lf._MISSION.clear(), lf._MISSION.update(saved)))
        lf._MISSION.clear()
        lf._MISSION["rows"] = {}

    def test_cap_miss_tries_again(self):
        run = mission.Run(29, 0.0)
        r = run.rows[3]
        r.update(start_at=0.0, spawned=1, alive=1, next_at=0.0)        # (the tick counted it before the spawn)
        with mock.patch.object(bots, "add_npc", lambda *a, **k: (None, [])), \
                mock.patch.object(lf, "match_settings", lambda: {}):
            out = lf._mission_spawn(run, 3, r["prop"], {"pos": [0, 0, 0]}, r["team"])
        self.assertEqual(out, [])
        self.assertEqual((r["spawned"], r["alive"]), (0, 0))
        self.assertIsNotNone(r["next_at"])

    def test_gone(self):
        saved = dict(bots._STATE.get("bots") or {})
        self.addCleanup(lambda: bots._STATE.__setitem__("bots", saved))
        bots._STATE["bots"] = {0x700: {"hp": 50}, 0x701: {"hp": 0}, 0x702: {"hp": 80, "removed": True}}
        self.assertFalse(lf._mission_npc_gone(0x700))
        self.assertTrue(lf._mission_npc_gone(0x701))
        self.assertTrue(lf._mission_npc_gone(0x702))
        self.assertTrue(lf._mission_npc_gone(0x703))


if __name__ == "__main__":
    unittest.main()
