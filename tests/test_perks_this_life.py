# SPDX-License-Identifier: AGPL-3.0-only
"""Dec 1: the server's perk checks (Blast Protection, Ammo Supply, Assist Expert, Hacker, Quick Recovery) read the
loadout of the life being played, not a class picked during the life for the next respawn."""
import unittest
from unittest import mock

from sightline_dev import login_flow


class PerksThisLife(unittest.TestCase):
    def _run(self, setting):
        player = mock.Mock(account_id=777, entity=4242)
        blocks = {b"LIFE": [(81,), (92,), None], b"NEXT": [(50,), None, None]}
        with mock.patch.object(login_flow.matchstate.MATCH, "players", {1: player}), \
                mock.patch.object(login_flow, "life_loadout_block", lambda p: b"LIFE"), \
                mock.patch.object(login_flow, "loadout_block", lambda aid, lo=None: b"NEXT"), \
                mock.patch.object(login_flow, "parse_loadout_block", lambda b, o: ({"x1": blocks[b]}, 0)), \
                mock.patch.object(login_flow, "match_settings", lambda: setting):
            return login_flow._perks_of(777), login_flow._perks_of(778)

    def test_this_lifes_perks(self):
        this, other = self._run({})
        self.assertEqual(this, [81, 92])
        self.assertEqual(other, [50])             # not in this match: the active loadout

    def test_setting_off_old_lookup(self):
        self.assertEqual(self._run({"perks_this_life": False})[0], [50])

    def test_quick_recovery_this_life(self):
        player = mock.Mock(account_id=777, entity=4242)
        blocks = {b"LIFE": [(login_flow.QUICK_RECOVERY_PERK,), None, None], b"NEXT": [(50,), None, None]}
        with mock.patch.object(login_flow.matchstate.MATCH, "players", {1: player}), \
                mock.patch.object(login_flow, "life_loadout_block", lambda p: b"LIFE"), \
                mock.patch.object(login_flow, "loadout_block", lambda aid, lo=None: b"NEXT"), \
                mock.patch.object(login_flow, "parse_loadout_block", lambda b, o: ({"x1": blocks[b]}, 0)), \
                mock.patch.object(login_flow, "match_settings", lambda: {}):
            self.assertEqual(login_flow._perk_regen(4242), login_flow.QUICK_RECOVERY_RATES)


if __name__ == "__main__":
    unittest.main()
