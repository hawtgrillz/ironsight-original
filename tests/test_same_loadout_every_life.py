# SPDX-License-Identifier: AGPL-3.0-only
"""A player's guns, attachments, charm, perks, gear and drones are the same in the first life (EnterGame 77), in what the
others are told (AddPlayer AF) and in every later life (the respawn's block): one builder, _life_of. (Dec 23, our own test)"""
import json
import os
import struct
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sightline_dev import bots  # noqa: E402
from sightline_dev import login_flow as lf  # noqa: E402
from sightline_dev.testpaths import REPLAY_17  # noqa: E402

# the recording where we have it, else the template every copy of the server comes with
TEMPLATE = str(REPLAY_17) if os.path.isfile(REPLAY_17) else os.path.join(os.path.dirname(lf.__file__), "match_template.bin")
AID = 5
SHIELD = 2016
DESERT_EAGLE = 185


def equip(slot, item):
    return lf._equip_reply(0, 0, slot, lf._uid_of_item(item)).hex()


def attach(weapon, slot, uid):
    return (b"\x56" + struct.pack("<QBQ", lf._uid_of_item(weapon), slot, uid)).hex()


def an_attachment():
    rows = lf._load_json_cached(lf.UNLOCK_SLOTS_PATH, {})["slots"]
    return next(lf._ITEM_UID_BASE + i for i, r in enumerate(rows) if len(r) == 4 and r[0] == 1)


@unittest.skipUnless(os.path.exists(REPLAY_17), "needs the recorded replay")
class SameEveryLife(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.equips = os.path.join(tmp.name, "equips.json")
        self.ms = {"map": 1001, "bots_per_team": 6, "room_ban_players": True, "shield_pistol_own_deagle": True}
        self.bans = 0
        for p in (mock.patch.object(lf, "match_settings", lambda: self.ms), mock.patch.object(lf, "REPLAY_PATH", TEMPLATE),
                  mock.patch.object(lf, "EQUIP_PATH", self.equips), mock.patch.dict(lf._SAVED_EQUIPS, {}, clear=True),
                  mock.patch.object(lf, "_owned_uids", lambda a: None), mock.patch.dict(lf._match_mode, {}),
                  mock.patch.object(lf, "room_value", lambda key, *a: (self.bans or None) if key == "bans" else None),
                  mock.patch.dict(lf.matchstate.MATCH.players, {}, clear=True)):
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(bots._STATE.__setitem__, "room_bans", 0)
        self.addCleanup(bots._STATE["bots"].clear)

    def three(self, saved, mode=1):
        """The first life, the others' view and a later life, without the place and the facing (each message has its own)."""
        with open(self.equips, "w") as f:
            json.dump({str(AID): saved, "_active": {str(AID): 0}}, f)
        lf._SAVED_EQUIPS.clear()
        lf.matchstate.MATCH.players.clear()
        p = lf.matchstate.Player(b"L" * 16, AID, "a player", 0x4B1, 0, None)
        lf.matchstate.MATCH.players[b"L" * 16] = p
        lf._match_mode[p.launch_id] = mode
        lf.new_match()
        first = next(m for m in lf.match_opening(AID, mode=mode) if m[0] == 0x77)
        others = next(m for m in lf.add_player_for(p) if m[0] == 0xAF)
        got = []
        for block, at in ((first, 23), (others, lf._parse_add_player(others) + 4), (lf.loadout_block(AID), 0)):
            d, _end = lf.parse_loadout_block(block, at)
            d.pop("head")
            tail = d.pop("tail")
            d["health"], d["role"] = tail[:4], tail[lf.gungame.ROLE_AT:]
            got.append(d)
        return got

    def same(self, saved, mode=1):
        first, others, later = self.three(saved, mode)
        self.assertEqual(first, later)
        self.assertEqual(others, later)
        return later

    def test_everything_saved(self):
        d = self.same({"0:0:0": equip(0, 20001), "0:0:1": equip(1, 20041), "0:8:1": equip(1, 15071),
                       "0:a:0": attach(20001, 0, an_attachment())})
        self.assertEqual((d["weapons"][0][0][1], d["weapons"][1][0][1]), (20001, 20041))
        self.assertTrue(d["weapons"][0][1] and any(d["weapons"][0][2]))          # (the attachment is on it)

    def test_nothing_saved(self):
        self.assertTrue(all(self.same({})["drones"]))                            # (the others were told a recorded player's)

    def test_other_modes_and_bans(self):
        saved = {"0:0:0": equip(0, 20001), "0:0:1": equip(1, 20041)}
        for mode in (1, 7, 25, 53, 69):
            for self.bans in (0, 9):
                with self.subTest(mode=mode, bans=self.bans):
                    self.same(saved, mode)

    def test_the_shields_own_desert_eagle(self):
        saved = {"0:0:0": equip(0, SHIELD)}
        for d in self.three(saved):
            self.assertEqual(d["weapons"][0][0][0], lf.SHIELD_GUN)
            self.assertEqual(d["weapons"][lf.SHIELD_PISTOL_SLOT][0][0], DESERT_EAGLE)
        self.ms["shield_pistol_own_deagle"] = False
        self.assertEqual(self.same(saved)["weapons"][lf.SHIELD_PISTOL_SLOT][0][0], lf.SHIELD_PISTOL)


if __name__ == "__main__":
    unittest.main()
