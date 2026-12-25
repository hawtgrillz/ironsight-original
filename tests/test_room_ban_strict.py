# SPDX-License-Identifier: AGPL-3.0-only
"""Dec 17, a player (test server custom room): a report. A bot with no class of its own fought with the mode's gun (Team Sniper's CheyTac), kept bots
kept a banned class, and a swap's or a pickup's gun skipped the ban. "room_ban_strict" (on by default)."""
import os
import struct
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import bots  # noqa: E402
from sightline_dev import login_flow as lf  # noqa: E402

ALL_GUNS = 0x1 | 0x2 | 0x4 | 0x8 | 0xF0
MELEE_ONLY = ALL_GUNS | bots.ROOM_BAN_LETHAL | 0x400 | 0x4000
CHEYTAC, KNIFE, AK = 124, 240, 1


def entry(gun):
    return struct.pack("<HHQB", gun, 1234, 0, 0)


class Strict(unittest.TestCase):
    def setUp(self):
        p = mock.patch.dict(bots._STATE, {"room_bans": MELEE_ONLY, "room_ban_no_drops": True,
                                          "room_ban_knife_bots": True, "room_ban_strict": True})
        p.start()
        self.addCleanup(p.stop)
        saved = bots._STATE.get("weapon_profile")
        self.addCleanup(bots._STATE.__setitem__, "weapon_profile", saved)
        bots.set_weapon_profile("sniper")                 # Team Sniper: the mode's gun is the CheyTac

    def test_a_bot_without_a_class_fights_with_its_knife(self):
        self.assertEqual(bots._profile()["weapon"], CHEYTAC)
        self.assertTrue(bots.room_melee_only({"gun": None}))
        bots._STATE["room_ban_strict"] = False
        self.assertFalse(bots.room_melee_only({"gun": None}))          # as before: it shot with the CheyTac

    def test_no_banned_gun_from_a_swap(self):
        ent = 0x7E78
        bots._STATE["bots"][ent] = {"block": b"x", "pos": [0.0, 0.0, 0.0]}
        self.addCleanup(bots._STATE["bots"].pop, ent, None)
        with mock.patch.object(bots, "_drop_pos", lambda v: (0.0, 0.0, 0.0)):
            self.assertEqual(bots.weapon_drop(ent, entry=entry(CHEYTAC)), [])
            bots._STATE["room_ban_strict"] = False
            self.assertNotEqual(bots.weapon_drop(ent, entry=entry(CHEYTAC)), [])

    def test_a_banned_gun_on_the_ground_stays_there(self):
        obj = 0x5EE1
        with bots._STATE["lock"]:
            bots._WEAPON_DROPS[obj] = entry(CHEYTAC)
        self.addCleanup(bots._WEAPON_DROPS.pop, obj, None)
        self.assertEqual(bots.pickup_weapon(0x4F5, b"\xb3" + struct.pack("<I", obj)), [])
        self.assertIn(obj, bots._WEAPON_DROPS)                          # left lying
        bots._STATE["room_bans"] = ALL_GUNS & ~0x4                       # sniper rifles allowed: picked up
        with mock.patch.object(bots, "swap_drop", lambda e: []):
            bots.pickup_weapon(0x4F5, b"\xb3" + struct.pack("<I", obj))
        self.assertNotIn(obj, bots._WEAPON_DROPS)

    def test_a_kept_bot_with_a_banned_class_is_dressed_again(self):
        with mock.patch.object(lf, "match_settings", lambda: {}):
            self.assertTrue(lf._bot_redress({"gun": CHEYTAC}, "sniper"))
            self.assertFalse(lf._bot_redress({"gun": KNIFE}, None))
            bots._STATE["room_bans"] = 0
            self.assertFalse(lf._bot_redress({"gun": CHEYTAC}, "sniper"))

    def test_no_bans_nothing_changes(self):
        bots._STATE["room_bans"] = 0
        self.assertFalse(bots.room_melee_only({"gun": None}))


if __name__ == "__main__":
    unittest.main()
