# SPDX-License-Identifier: AGPL-3.0-only
"""train_near (Nov 13: Station's very first train pushed them away
instead of killing): logged once per run at each distance step."""
import unittest
from unittest import mock

from sightline_dev import hazards, login_flow as lf


class TrainNear(unittest.TestCase):
    def setUp(self):
        saved = dict(hazards._S)
        self.addCleanup(lambda: (hazards._S.clear(), hazards._S.update(saved)))
        hazards.reset(1024)
        hazards.on_sent(1024, [b"\x98" + bytes([20]) + b"run_ani_train_anima1"], now=100.0)
        self.addCleanup(lf._TRAIN_NEAR.clear)
        self.logged = []
        patch = mock.patch.object(lf, "_log_event", lambda ev, **kw: self.logged.append((ev, kw)))
        patch.start()
        self.addCleanup(patch.stop)

    def test_gap_and_steps(self):
        b = hazards.HAZARDS[1024][0]["box"]
        front = b["z0"] + b["speed"] * 2.0 + b["z_half"]
        g = hazards.box_gap(1024, [437.0, 0.0, front + 800.0], 0, now=102.0)
        self.assertAlmostEqual(g[0], 800.0, delta=1)
        self.assertAlmostEqual(g[1], 2.0)
        self.assertIsNone(hazards.box_gap(1024, [0.0, 0.0, front], 0, now=102.0))     # off the track
        vp = {"pos": [437.0, 0.0, front + 800.0], "t": 102.0}
        lf._train_near_note(1024, 0, 7, vp, 102.0)
        lf._train_near_note(1024, 0, 7, vp, 102.0)                                  # once per step
        self.assertEqual([kw["ahead_cm"] for _e, kw in self.logged], [800])
        vp["pos"] = [437.0, 0.0, front + 1715.0 * 0.1 + 400.0]
        lf._train_near_note(1024, 0, 7, vp, 102.1)
        self.assertEqual(len(self.logged), 2)


if __name__ == "__main__":
    unittest.main()
