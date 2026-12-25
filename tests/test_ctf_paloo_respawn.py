# SPDX-License-Identifier: AGPL-3.0-only
"""Dec 17 (a player): Paloo's midfield Team Deathmatch point is no
CTF spawn any more, and a bot comes back from a respawn with no target, so its first shot waits for its reaction."""
import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import ctf  # noqa: E402
from sightline_dev import login_flow as lf  # noqa: E402
from sightline_dev.testpaths import REPLAY_17 as _REPLAY_17  # noqa: E402

HERE = Path(__file__).resolve().parents[1] / "sightline_dev"
bots = lf.bots
ENT = 0x0BAD0002


class PalooSpawns(unittest.TestCase):
    def test_the_midfield_point_is_out_and_both_sides_keep_six(self):
        pts = [tuple(p) for p in lf._bsn_spawns()["1027"]["respawn"]]
        self.assertTrue(any(abs(p[0] + 384) < 5 and abs(p[2] + 833) < 5 for p in pts))   # a TDM point still
        sp = ctf.team_spawns(1027, pts)
        self.assertFalse(any(abs(p[0] + 384) < 5 and abs(p[2] + 833) < 5 for v in sp.values() for p in v))
        self.assertTrue(all(len(v) >= ctf.MIN_SIDE_POINTS for v in sp.values()))


@unittest.skipUnless(Path(_REPLAY_17).exists(), "needs the recorded replay")
class RespawnTarget(unittest.TestCase):
    def setUp(self):
        self.addCleanup(lf.__setattr__, "REPLAY_PATH", lf.REPLAY_PATH)
        lf.REPLAY_PATH = str(_REPLAY_17)
        saved = dict(bots._STATE.get("bots", {}))
        self.addCleanup(bots._STATE.__setitem__, "bots", saved)
        self.addCleanup(bots._STATE.__setitem__, "respawn_reset_target", bots._STATE.get("respawn_reset_target", True))
        block = lf.build_loadout_block(lf._recorded_block())
        bots._STATE["bots"] = {ENT: {"id": 0x7F000002, "block": block, "af": None, "ent_at": None, "hp": 0.0,
                                     "team": 0, "pos": [0.0, 0.0, 0.0], "target": 777}}

    def new_bot(self):
        bots.resurrect(ENT)
        (new,) = [e for e in bots._STATE["bots"] if e != ENT]
        return bots._STATE["bots"][new]

    def test_a_respawned_bot_has_no_target(self):
        bots._STATE["respawn_reset_target"] = True
        self.assertIsNone(self.new_bot().get("target"))

    def test_the_switch_off_keeps_it(self):
        bots._STATE["respawn_reset_target"] = False
        self.assertEqual(self.new_bot().get("target"), 777)


if __name__ == "__main__":
    unittest.main()
