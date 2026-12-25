# SPDX-License-Identifier: AGPL-3.0-only
"""Perks went missing on death (Oct 23, the owner).

The official server's ExecuteSkill c3 carries the three perks of the loadout
being played (u32 player id, then u16 1 + u16 perk for each; the perks are
the loadout block's three skill refs: x1 [15, 82, 93] <-> c3 0f 52 5d).
Ours sent the player's recorded perks at the start and another recorded
player's after every respawn, and never the perks the player picked.
"""
import json
import os
import struct
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import login_flow as lf  # noqa: E402
from sightline_dev.testpaths import REPLAY_17 as _REPLAY_17  # noqa: E402

REPLAY = Path(_REPLAY_17)


class S:
    account_id = 91
    launch_id = b"p" * 8


def perk(slot, n=0):
    """uid and perk id of the n-th perk of an item slot (8, 9, 10)."""
    slots = json.load(open(lf.UNLOCK_SLOTS_PATH))["slots"]
    found = [(lf._ITEM_UID_BASE + i, x[3]) for i, x in enumerate(slots)
             if len(x) == 4 and x[0] == lf.PERK_TYPE and x[1] == slot]
    return found[n]


def equip(uid, lo, slot=0xFF):
    return b"\x55\x00" + struct.pack("<QBBQ", uid, lo, slot, 0)


def perks_of(c3):
    n = (len(c3) - 5) // 4
    return [struct.unpack_from("<HH", c3, 5 + 4 * i) for i in range(n)]


@unittest.skipUnless(REPLAY.exists(), "needs the recorded replay")
class Perks(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.saved = lf.EQUIP_PATH, lf.REPLAY_PATH
        lf.EQUIP_PATH = os.path.join(self.tmp.name, "equips.json")
        lf.REPLAY_PATH = str(REPLAY)

    def tearDown(self):
        lf.EQUIP_PATH, lf.REPLAY_PATH = self.saved
        self.tmp.cleanup()

    def pick(self, lo=1):
        chosen = [perk(8, 1), perk(9, 0), perk(10, 2)]
        for uid, _p in chosen:
            lf.equip_item(S(), equip(uid, lo))
        return [p for _uid, p in chosen]

    def test_respawn_skills_are_the_players_own(self):
        want = self.pick()
        c3 = lf._skills_msg(S())
        self.assertEqual(c3[:5], b"\xc3" + struct.pack("<I", S.account_id))
        self.assertEqual(perks_of(c3), [(1, p) for p in want])

    def test_loadout_block_carries_them(self):
        want = self.pick()
        d, _ = lf.parse_loadout_block(lf.loadout_block(S.account_id), 0)
        self.assertEqual([r[0] for r in d["x1"]], want)

    def test_join_and_respawn_send_the_same(self):
        self.pick()
        opening = lf.match_opening(S.account_id)
        own = [m for m in opening if m[:1] == b"\xc3" and m[1:5] == struct.pack("<I", S.account_id)]
        self.assertEqual(own, [lf._skills_msg(S())])

    def test_each_loadout_keeps_its_perks(self):
        a = self.pick(1)
        b_uid, b = perk(8, 3)
        lf.equip_item(S(), equip(b_uid, 2))
        self.assertEqual(perks_of(lf._skills_msg(S()))[0], (1, b))
        lf._set_active_loadout(S.account_id, 1)
        self.assertEqual([p for _one, p in perks_of(lf._skills_msg(S()))], a)

    def test_without_picks_the_start_and_respawns_agree(self):
        first = perks_of(lf._skills_msg(S()))
        self.assertEqual(len(first), 3)
        d, _ = lf.parse_loadout_block(lf.loadout_block(S.account_id), 0)
        self.assertEqual([(1, r[0]) for r in d["x1"]], first)


@unittest.skipUnless(REPLAY.exists(), "needs the recorded replay")
class AmmoSupply(unittest.TestCase):
    """Oct 25, a player: with the Ammo Supply perk, walking over a kill drop's
    magazines took them away and gave no ammo."""

    def setUp(self):
        from sightline_dev import matchstate
        self.ms = matchstate
        self.tmp = tempfile.TemporaryDirectory()
        self.saved = lf.EQUIP_PATH, lf.REPLAY_PATH
        lf.EQUIP_PATH = os.path.join(self.tmp.name, "equips.json")
        lf.REPLAY_PATH = str(REPLAY)
        matchstate.MATCH.players.clear()
        lf.bots._PLAYERS.clear()
        self.sent = []
        self.addCleanup(setattr, lf, "_broadcast", lf._broadcast)
        lf._broadcast = self.sent.extend
        self.player, _ = matchstate.MATCH.join(S.launch_id, S.account_id, "p", None)
        self.addCleanup(matchstate.MATCH.players.clear)
        self.addCleanup(setattr, lf.bots, "DROPS", lf.bots.DROPS)
        lf.bots.DROPS = True
        lf.bots._PLAYERS[self.player.entity] = {"pos": [0.0, 0.0, 0.0], "team": 1}

    def tearDown(self):
        lf.EQUIP_PATH, lf.REPLAY_PATH = self.saved
        self.tmp.cleanup()

    def drop(self):
        b1 = lf.bots.kill_drop(0x2001, self.player.entity, pos=[10.0, 0.0, 10.0])[0]
        return struct.unpack_from("<I", b1, 14)[0]

    def take(self, obj):
        session = type("Sess", (), {"launch_id": S.launch_id, "account_id": S.account_id})()
        return lf.pickup(session, b"\xb3" + struct.pack("<I", obj))

    def shoot(self, n):
        lf.bots.reset_player(self.player.entity)
        lf.bots._PLAYERS[self.player.entity].update(pos=[0.0, 0.0, 0.0], team=1)
        lf.ammo_weapon_change(self.player.entity, 0)
        shot = b"\xf1" + struct.pack("<I3h3hIHI", self.player.entity, 0, 0, 0, 1, 0, 1, 0, 0, 0)
        for _ in range(n):
            lf.ammo_fired(self.player.entity, shot)

    def refills(self):
        return [m for m in self.sent if m[:1] == b"\x9c"]

    def test_the_guns_are_refilled(self):
        slots = json.load(open(lf.UNLOCK_SLOTS_PATH))["slots"]
        uid = next(lf._ITEM_UID_BASE + i for i, x in enumerate(slots)
                   if len(x) == 4 and x[0] == lf.PERK_TYPE and x[3] == lf.AMMO_SUPPLY_PERK)
        lf.equip_item(S(), equip(uid, 0))
        lf._set_active_loadout(S.account_id, 0)
        self.assertIn(lf.AMMO_SUPPLY_PERK, lf._perks_of(S.account_id))
        self.shoot(10)
        out = self.take(self.drop())
        self.assertEqual(out, [])
        self.assertEqual(self.sent[0][:1], b"\xb4")                 # the drop goes, for everyone
        refills = self.refills()                                     # then a 9c per gun, to everyone
        self.assertEqual([m[:5] for m in refills], [b"\x9c" + struct.pack("<I", self.player.entity)] * 2)
        gun, mag, reserve = struct.unpack_from("<HHH", refills[0], 13)
        self.assertEqual((mag, reserve), (20, 100))                  # the magazine as it was, +1 in reserve

    def test_without_the_perk_the_picker_still_gets_them(self):
        # official: 246 refills went to players without Ammo Supply
        self.shoot(10)
        self.take(self.drop())
        self.assertEqual(self.sent[0][:1], b"\xb4")
        self.assertEqual(len(self.refills()), 2)

    def test_full_guns_only_take_the_drop(self):
        self.shoot(0)
        self.take(self.drop())
        self.assertEqual(self.sent[0][:1], b"\xb4")
        self.assertEqual(self.refills(), [])


if __name__ == "__main__":
    unittest.main()
