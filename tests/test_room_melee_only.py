# SPDX-License-Identifier: AGPL-3.0-only
"""Dec 16, a player, a custom "Melee only" room (every gun type and Lethal set Unused): a report. A bot whose gun the room set Unused fights with its
knife only (bots.room_melee_only), throws no frag when Lethal is Unused, and a banned gun never drops."""
import os
import struct
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import bots  # noqa: E402
from sightline_dev import login_flow  # noqa: E402,F401  (wires the hooks)

ALL_GUNS = 0x1 | 0x2 | 0x4 | 0x8 | 0xF0
MELEE_ONLY_ROOM = ALL_GUNS | bots.ROOM_BAN_LETHAL | 0x400 | 0x4000


def rifle():
    bots.gun_fire(1)
    return next(g for g, f in bots._GUN_FIRE.items() if f and f[0] == 0)


class RoomMeleeOnly(unittest.TestCase):
    def setUp(self):
        p = mock.patch.dict(bots._STATE, {"room_bans": MELEE_ONLY_ROOM})
        p.start()
        self.addCleanup(p.stop)
        self.gun = rifle()

    def test_a_bot_with_a_banned_gun_is_knife_only(self):
        self.assertTrue(bots.room_melee_only({"gun": self.gun}))
        bots._STATE["room_ban_knife_bots"] = False
        self.assertFalse(bots.room_melee_only({"gun": self.gun}))

    def test_not_when_melee_is_banned_too_or_no_bans(self):
        bots._STATE["room_bans"] = MELEE_ONLY_ROOM | bots.ROOM_BAN_MELEE
        self.assertFalse(bots.room_melee_only({"gun": self.gun}))
        bots._STATE["room_bans"] = 0
        self.assertFalse(bots.room_melee_only({"gun": self.gun}))

    def test_an_allowed_gun_shoots(self):
        bots._STATE["room_bans"] = ALL_GUNS & ~0x1          # rifles left
        self.assertFalse(bots.room_melee_only({"gun": self.gun}))

    def test_aims_with_nothing(self):
        bot = {"gun": self.gun, "target": 5, "next_shot": 0.0}
        self.assertEqual(bots.aim_state(bot, 10.0), bots.STATE_BYTE)

    def test_no_frag_with_lethal_unused(self):
        bot = {"gun": self.gun, "hp": 100, "pos": [0.0, 0.0, 0.0]}
        with mock.patch.dict(bots._STATE, {"bot_grenades": True, "grenade_mode": True}):
            self.assertFalse(bots._bot_grenade(1, bot, 2, (800.0, 0.0, 0.0), 800.0, 10.0, []))

    def test_a_banned_gun_does_not_drop(self):
        ent = 0x7E77
        entry = struct.pack("<HHQB", self.gun, 1234, 0, 0)
        bots._STATE["bots"][ent] = {"block": b"x", "pos": [0.0, 0.0, 0.0], "gun": self.gun}
        self.addCleanup(bots._STATE["bots"].pop, ent, None)
        with mock.patch.dict(bots._STATE, {"weapon_entry_hook": lambda v: entry}), \
                mock.patch.object(bots, "_drop_pos", lambda v: (0.0, 0.0, 0.0)), \
                mock.patch.object(bots, "_picked_entry", lambda v: None):
            self.assertEqual(bots.weapon_drop(ent), [])
            bots._STATE["room_ban_no_drops"] = False
            self.assertNotEqual(bots.weapon_drop(ent), [])


if __name__ == "__main__":
    unittest.main()
