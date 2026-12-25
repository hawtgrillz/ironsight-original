# SPDX-License-Identifier: AGPL-3.0-only
"""A bot off a high edge falls, it isn't on the floor below at once ("bot_fall_time", off unless set; Dec 24, Dam)."""
from pathlib import Path
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import bots  # noqa: E402

EDGE, FLOOR = [0.0, 700.0, 0.0], [60.0, 0.0, 0.0]


class BotFallTime(unittest.TestCase):
    def setUp(self):
        for p in (mock.patch.dict(bots._STATE, {"fall_time": True, "ladders": False, "elevators": None, "sight3d": None,
                                                "point_hold": False, "finished": False, "paused": False}),
                  mock.patch.dict(bots._NAV, {"nodes": [EDGE, FLOOR], "edges": [[1], [0]]}),
                  mock.patch.object(bots, "is_live", lambda *a: True),
                  mock.patch.object(bots, "_danger_ahead", lambda *a: False)):
            p.start()
            self.addCleanup(p.stop)

    def bot(self):
        return {"pos": list(EDGE), "path": [1], "last": 0.0, "yaw": 0, "team": 0, "hp": 100.0}

    def heights(self, b, ticks=20):
        out = []
        for i in range(1, ticks + 1):
            bots._advance(b, i * 0.2)
            out.append(b["pos"][1])
            if b["pos"][1] <= 0.0:
                break
        return out

    def test_off_as_before(self):
        bots._STATE["fall_time"] = False
        self.assertEqual(self.heights(self.bot()), [0.0])

    def test_it_takes_the_time_of_a_fall(self):
        b = self.bot()
        h = self.heights(b)
        self.assertEqual(h[-1], 0.0)
        self.assertEqual(h, sorted(h, reverse=True))
        self.assertAlmostEqual(len(h) * 0.2, (2 * 700.0 / bots.FALL_GRAVITY) ** 0.5, delta=0.21)     # 1.2 s from 7 m
        self.assertNotIn("falling", b)

    def test_the_falling_pose_and_a_respawn_ends_it(self):
        b = self.bot()
        bots._advance(b, 0.2)
        self.assertEqual((b["vault_code"], b["moving"]), (bots.FALL_CODE, True))
        b["pos"] = [5000.0, 20.0, 5000.0]
        self.assertFalse(bots._falling(b, 0.4))
        self.assertEqual(b["pos"], [5000.0, 20.0, 5000.0])

    def test_a_step_down_is_no_fall(self):
        bots._NAV["nodes"] = [EDGE, [60.0, 600.0, 0.0]]
        b = self.bot()
        bots._advance(b, 0.2)
        self.assertNotIn("falling", b)


if __name__ == "__main__":
    unittest.main()
