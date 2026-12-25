# SPDX-License-Identifier: AGPL-3.0-only
"""The perks of the loadout a player picked count in the modes that give everyone the same guns (Dec 22, a tester): the mode's block changes the guns, never the perks (x1)."""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import login_flow as lf  # noqa: E402
from sightline_dev.testpaths import REPLAY_17  # noqa: E402

ACCOUNT = 987001
MODES = (7, 25, 47, 49, 52, 61, 62, 64, 65, 67, 68, 69, 70, 71)


class Perks(unittest.TestCase):
    def setUp(self):
        self.lo = {str(ACCOUNT): 0}
        self.mode = 1
        for p in (mock.patch.object(lf, "_account_mode", lambda a: self.mode),
                  mock.patch.object(lf, "_set_active_loadout", lambda a, lo: self.lo.__setitem__(str(a), lo)),
                  mock.patch.dict(lf._LOBBY_PICK), mock.patch.dict(lf._LIFE_LO)):
            p.start()
            self.addCleanup(p.stop)

    @unittest.skipUnless(os.path.exists(REPLAY_17), "needs the recorded replay")
    def test_every_one_weapon_mode_keeps_the_perks(self):
        d, _ = lf.parse_loadout_block(lf.loadout_block(ACCOUNT), 0)
        for perks in ([(7, None, 1), (9, None, 2), (11, None, 3)], [None, (4, None, 5), None]):
            for mode in MODES:
                got = lf._force_mode_weapon(dict(d, x1=list(perks)), mode)
                self.assertEqual(got["x1"], perks, mode)

    def test_a_mode_without_the_choice_keeps_the_last_pick(self):
        class S:
            account_id = ACCOUNT
        lf.note_entry_loadout(S(), bytes.fromhex("770000000001000000120000000808"))
        self.assertEqual(self.lo[str(ACCOUNT)], 8)
        lf.note_entry_loadout(S(), bytes.fromhex("770000000001000000120000000a0a"))     # 10: none asked for
        self.assertEqual(self.lo[str(ACCOUNT)], 8)


if __name__ == "__main__":
    unittest.main()
