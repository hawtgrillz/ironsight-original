# SPDX-License-Identifier: AGPL-3.0-only
"""(Dec 14) A dead player's dropped gun (and sidearm) come from this life's loadout, not the one picked for
the next life."""
from __future__ import annotations

from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sightline_dev.testpaths import REPLAY_17 as _REPLAY_17  # noqa: E402
from sightline_dev import bots  # noqa: E402
from sightline_dev import login_flow as lf, matchstate  # noqa: E402

REPLAY = Path(_REPLAY_17)


@unittest.skipUnless(REPLAY.exists(), "needs the recorded replay")
class LifeLoadoutDrop(unittest.TestCase):
    def setUp(self):
        self.addCleanup(setattr, lf, "REPLAY_PATH", lf.REPLAY_PATH)
        lf.REPLAY_PATH = str(REPLAY)
        matchstate.MATCH.players.clear()
        self.addCleanup(matchstate.MATCH.players.clear)
        saved = bots._PLAYERS.copy()
        self.addCleanup(lambda: (bots._PLAYERS.clear(), bots._PLAYERS.update(saved)))

    def _block(self, gun_base, gun_item, side_base, side_item):
        d, _end = lf.parse_loadout_block(lf.loadout_block(1), 0)
        d = dict(d)
        weapons = list(d["weapons"])
        weapons[0] = [(gun_base, gun_item, 0), 0, []]
        weapons[1] = [(side_base, side_item, 0), 0, []]
        d["weapons"] = weapons
        return lf.build_loadout_block(d)

    def test_the_drop_is_this_lifes_gun(self):
        now_block = self._block(1, 101, 30, 3001)          # what the character holds this life
        next_block = self._block(5, 105, 31, 3002)         # picked while alive, for the next life

        class P:
            account_id, entity, launch_id = 1, 0x3001, b"S" * 16
        p = P()
        matchstate.MATCH.players[p.launch_id] = p
        bots._PLAYERS[p.entity] = {"life_block": now_block}
        orig = lf.loadout_block
        self.addCleanup(setattr, lf, "loadout_block", orig)
        lf.loadout_block = lambda account_id, lo=None: next_block
        want_gun = lf._drop_entry(lf.parse_loadout_block(now_block, 0)[0]["weapons"][0])
        want_side = lf._drop_entry(lf.parse_loadout_block(now_block, 0)[0]["weapons"][1])
        self.assertEqual(lf._weapon_entry_of(p.entity), want_gun)
        self.assertEqual(lf._sidearm_entry_of(p.entity), want_side)
        self.assertNotEqual(want_gun, lf._drop_entry(lf.parse_loadout_block(next_block, 0)[0]["weapons"][0]))
        # no kept change (nothing recorded for this life): the active loadout, as before
        bots._PLAYERS[p.entity] = {}
        self.assertEqual(lf._weapon_entry_of(p.entity),
                         lf._drop_entry(lf.parse_loadout_block(next_block, 0)[0]["weapons"][0]))


if __name__ == "__main__":
    unittest.main()
