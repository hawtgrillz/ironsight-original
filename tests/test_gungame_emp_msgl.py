# SPDX-License-Identifier: AGPL-3.0-only
"""Nov 9, players' idea: Gun Game's EMP MSGL can hurt
like the M320, behind "gungame_emp_msgl_damage" (off until the owner picks it)."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import login_flow as lf  # noqa: E402

bots, gungame = lf.bots, lf.gungame


class EmpMsgl(unittest.TestCase):
    def setUp(self):
        saved = (bots._STATE.get("gungame_emp_msgl_damage"), dict(gungame.S))
        def restore():
            bots._STATE["gungame_emp_msgl_damage"] = saved[0]
            gungame.S.clear(); gungame.S.update(saved[1])
        self.addCleanup(restore)

    def test_off_it_does_its_own_damage(self):
        bots._STATE["gungame_emp_msgl_damage"] = False
        gungame.start(0)
        self.assertAlmostEqual(bots.explosive_damage(bots.EMP_MSGL, 50.0), 3.0)

    def test_on_in_gun_game_it_hurts_like_the_m320(self):
        bots._STATE["gungame_emp_msgl_damage"] = True
        gungame.start(0)
        self.assertAlmostEqual(bots.explosive_damage(bots.EMP_MSGL, 50.0), bots.explosive_damage(bots.M320, 50.0))
        self.assertGreater(bots.explosive_damage(bots.EMP_MSGL, 300.0), 20.0)

    def test_on_outside_gun_game_nothing_changes(self):
        bots._STATE["gungame_emp_msgl_damage"] = True
        gungame.reset()
        self.assertAlmostEqual(bots.explosive_damage(bots.EMP_MSGL, 50.0), 3.0)

    def test_the_setting_reaches_the_bots(self):
        ms = lf.match_settings()
        self.addCleanup(bots.set_extras, ms)
        bots.set_extras(dict(ms, gungame_emp_msgl_damage=True))
        self.assertTrue(bots._STATE["gungame_emp_msgl_damage"])
        bots.set_extras({k: v for k, v in ms.items() if k != "gungame_emp_msgl_damage"})
        self.assertFalse(bots._STATE["gungame_emp_msgl_damage"])


class SpareAmmo(unittest.TestCase):
    """Nov 10, a player's report"""

    def reserve_of(self, w):
        import struct
        b5 = gungame.give_msgs(0x401, w)[0]
        return struct.unpack_from("<HH", b5, len(b5) - 4)

    def test_a_gun_with_no_spare_ammo_gets_five_magazines(self):
        from unittest import mock
        msgl = {"item": 2013, "base": 205, "slot": 1, "mag": 6, "reserve": 0, "att": None}
        with mock.patch.object(lf, "match_settings", lambda: {}):
            self.assertEqual(self.reserve_of(msgl), (6, 30))
            # the M320: 2 shells more (Nov 10)
            self.assertEqual(self.reserve_of(dict(msgl, base=193, mag=1, reserve=1)), (1, 3))
            self.assertEqual(self.reserve_of(dict(msgl, base=4, mag=30, reserve=90)), (30, 90))   # others as they were
        with mock.patch.object(lf, "match_settings", lambda: {"gungame_extra_reserve": {}}):
            self.assertEqual(self.reserve_of(dict(msgl, base=193, mag=1, reserve=1)), (1, 1))
        with mock.patch.object(lf, "match_settings", lambda: {"gungame_empty_reserve_mags": 0}):
            self.assertEqual(self.reserve_of(msgl), (6, 0))

    def test_a_respawn_keeps_the_spare_magazines(self):
        """Nov 10, a player's report: the respawn's first ChangeWeapon 9c."""
        import struct
        from unittest import mock
        msgl = {"item": 2013, "base": 205, "slot": 1, "mag": 6, "reserve": 0, "att": None}
        d = {"weapons": [None, [(205, 2013, 0), 0, []]] + [None] * 11}
        player = mock.Mock(entity=0x401, account_id=77)
        with mock.patch.object(lf, "match_settings", lambda: {}), \
                mock.patch.object(lf.gungame, "active", lambda: True), \
                mock.patch.object(lf.gungame, "weapon", lambda key: msgl), \
                mock.patch.object(lf, "_ammo_state", lambda e: None), \
                mock.patch.object(lf.bots, "picked_gun", lambda e: None), \
                mock.patch.dict(lf.bots.GUNS, {205: {"mag": 6, "max_ammo": 6}}), \
                mock.patch.object(lf.matchstate.MATCH, "players", {"x": player}), \
                mock.patch.object(lf, "loadout_block", lambda aid: b""), \
                mock.patch.object(lf, "parse_loadout_block", lambda b, o: (d, 0)):
            msg = lf._ammo_of(0x401, 1)
            self.assertEqual(struct.unpack_from("<HHH", msg, 13), (205, 6, 30))
            with mock.patch.object(lf.gungame, "active", lambda: False):
                self.assertEqual(struct.unpack_from("<HHH", lf._ammo_of(0x401, 1), 13), (205, 6, 0))


if __name__ == "__main__":
    unittest.main()
