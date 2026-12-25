# SPDX-License-Identifier: AGPL-3.0-only
"""Loadout bugs reported by a player (Oct 23).

1. Attachments are kept per loadout: the same gun can carry different parts in
   two loadouts, and a match uses the parts of the loadout being played.
2. The recording's own items (official uids) are not sent; their uids map to
   the unlocked copies, in requests and in saved equips, so a match never
   falls back to the AK-12 for them.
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
RECORDED_DSR = 0x0A1F1071        # the recorded player's skinned gun (item 30527)


class S:
    account_id = 88
    launch_id = b"k" * 8


def items(kind, n=2):
    slots = json.load(open(lf.UNLOCK_SLOTS_PATH))["slots"]
    return [lf._ITEM_UID_BASE + i for i, x in enumerate(slots) if len(x) == 4 and x[0] == kind][:n]


def parts_of_kinds(n):
    """n attachments of different kinds (one never replaces another)."""
    slots = json.load(open(lf.UNLOCK_SLOTS_PATH))["slots"]
    out, kinds = [], set()
    for i, x in enumerate(slots):
        if len(x) == 4 and x[0] == lf.ATTACHMENT_TYPE and x[1] not in kinds:
            kinds.add(x[1])
            out.append(lf._ITEM_UID_BASE + i)
            if len(out) == n:
                return out
    raise AssertionError("not enough attachment kinds")


def primary():
    slots = json.load(open(lf.UNLOCK_SLOTS_PATH))["slots"]
    return next(lf._ITEM_UID_BASE + i for i, x in enumerate(slots) if len(x) == 4 and x[0] == 0 and x[1] == 0)


def equip(uid, lo, slot=0xFF):
    return b"\x55\x00" + struct.pack("<QBBQ", uid, lo, slot, 0)


def attach(att, lo, slot, weapon):
    return b"\x55\x00" + struct.pack("<QBBQ", att, lo, slot, weapon)


def parts_of(frames, weapon):
    return {struct.unpack_from("<QBQ", f, 1)[1]: struct.unpack_from("<QBQ", f, 1)[2]
            for f in frames if f[0] == 0x56 and struct.unpack_from("<Q", f, 1)[0] == weapon}


class Client:
    """The game's loadouts as the lobby frames leave them: EquipItem 55 00
    sets a loadout's gun (and clears its parts), EquipAttachItem 56 puts a
    part on the gun of the FIRST loadout holding it (0x1402DD8F0), and
    RemoveEquipItem 57 empties the first slot holding a uid (0x1402DD630)."""

    def __init__(self):
        self.lo = {L: {} for L in range(10)}

    def feed(self, frames):
        for f in frames:
            if f[:2] == b"\x55\x00":
                uid = struct.unpack_from("<Q", f, 4)[0]
                itype, islot = lf._item_kind(uid)
                if itype == lf.WEAPON_TYPE:
                    self.lo[f[2]][islot if f[3] == 0xFF else f[3]] = [uid, {}]
            elif f[:1] == b"\x56":
                w, aslot, att = struct.unpack_from("<QBQ", f, 1)
                for L in range(10):
                    hit = next((v for _s, v in sorted(self.lo[L].items()) if v[0] == w), None)
                    if hit is not None:
                        hit[1][aslot] = att
                        break
            elif f[:1] == b"\x57":
                uid = struct.unpack_from("<Q", f, 1)[0]
                for L in range(10):
                    k = next((k for k, v in sorted(self.lo[L].items()) if v[0] == uid), None)
                    if k is not None:
                        del self.lo[L][k]
                        break
        return self

    def parts(self, L, gun):
        hit = next((v for v in self.lo[L].values() if v[0] == gun), None)
        return None if hit is None else dict(hit[1])


def login(account_id):
    return Client().feed(lf.default_equips(account_id) + lf.saved_equips(account_id))


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.saved = lf.EQUIP_PATH
        lf.EQUIP_PATH = os.path.join(self.tmp.name, "equips.json")

    def tearDown(self):
        lf.EQUIP_PATH = self.saved
        self.tmp.cleanup()


class AttachmentsPerLoadout(Base):
    def test_two_loadouts_keep_their_own_parts(self):
        gun = primary()
        a, b = items(lf.ATTACHMENT_TYPE)
        lf.equip_item(S(), equip(gun, 1))
        lf.equip_item(S(), equip(gun, 2))
        lf.equip_item(S(), attach(a, 1, 0, gun))
        lf.equip_item(S(), attach(b, 2, 0, gun))
        self.assertEqual(parts_of(lf.saved_equips(S.account_id, 1), gun), {0: a})
        self.assertEqual(parts_of(lf.saved_equips(S.account_id, 2), gun), {0: b})

    def test_match_uses_the_played_loadout(self):
        gun = primary()
        a, b = items(lf.ATTACHMENT_TYPE)
        for lo, att in ((1, a), (2, b)):
            lf.equip_item(S(), equip(gun, lo))
            lf.equip_item(S(), attach(att, lo, 0, gun))
        for lo, att in ((1, a), (2, b)):
            lf._set_active_loadout(S.account_id, lo)
            d = {"weapons": [None] * 13, "emotes": [None] * 4, "gear": [None] * 10, "drones": [None] * 3}
            out = lf.apply_equips(d, S.account_id)
            w0 = out["weapons"][0]
            self.assertEqual(w0[0][2], gun)
            self.assertEqual(w0[2][0][2], att, f"loadout {lo}")

    def test_reequip_sends_that_loadouts_parts(self):
        gun = primary()
        a, b = items(lf.ATTACHMENT_TYPE)
        lf.equip_item(S(), equip(gun, 1))
        lf.equip_item(S(), attach(a, 1, 0, gun))
        lf.equip_item(S(), attach(b, 2, 0, gun))
        game = login(S.account_id)
        game.feed(lf.equip_item(S(), equip(gun, 2)))
        self.assertEqual(game.parts(2, gun), {0: b})
        self.assertEqual(game.parts(1, gun), {0: a})            # loadout 1 as it was

    def test_lobby_shows_every_loadouts_parts(self):
        """At login every loadout's parts show on its own gun, also for a
        gun in several loadouts (Oct 27: parts put on in
        Loadout 3 turned up in Loadout 1)."""
        gun = primary()
        other = next(u for u in items(0, 50) if u != gun and lf._item_info(u)[1] == 0)
        a, b = items(lf.ATTACHMENT_TYPE)
        lf.equip_item(S(), equip(gun, 1))
        lf.equip_item(S(), attach(a, 1, 0, gun))
        lf.equip_item(S(), equip(other, 2))
        lf.equip_item(S(), attach(b, 2, 1, other))
        lf.equip_item(S(), equip(gun, 3))
        lf.equip_item(S(), attach(b, 3, 0, gun))
        lf._set_active_loadout(S.account_id, 1)
        game = login(S.account_id)
        self.assertEqual(game.parts(1, gun), {0: a})
        self.assertEqual(game.parts(2, other), {1: b})
        self.assertEqual(game.parts(3, gun), {0: b})
        self.assertEqual(game.parts(0, gun), {})               # the default kit's copy: bare
        self.assertEqual(parts_of(lf.saved_equips(S.account_id, 2), gun), {})   # a match: its own only

    def test_an_empty_slot_of_the_active_loadout_stays_empty(self):
        """A gun in two loadouts: a part only the other loadout has does
        not show on it in this one (review, Oct 24)."""
        gun = primary()
        a, b = parts_of_kinds(2)        # two kinds: b never replaces a
        lf.equip_item(S(), equip(gun, 1))
        lf.equip_item(S(), attach(a, 1, 0, gun))
        lf.equip_item(S(), equip(gun, 3))
        lf.equip_item(S(), attach(b, 3, 1, gun))          # slot 1: only loadout 3
        for active in (1, 3):
            lf._set_active_loadout(S.account_id, active)
            game = login(S.account_id)
            self.assertEqual(game.parts(1, gun), {0: a})
            # since Nov 5 the gun brought loadout 1's part into loadout 3
            # when it was put there (CopyLoadout); b stays loadout 3's only
            self.assertEqual(game.parts(3, gun), {0: a, 1: b})

    def test_a_part_put_on_in_a_later_loadout_lands_there(self):
        """Oct 27, a player: a bullet and a charm put on the
        TAC-OPS in Loadout 3 showed on Loadout 1's TAC-OPS, and Loadout 3
        stayed "No Ammo"."""
        gun = primary()
        a, b = parts_of_kinds(2)        # two kinds: b never replaces a
        lf.equip_item(S(), equip(gun, 0))
        lf.equip_item(S(), attach(a, 0, 0, gun))
        lf.equip_item(S(), equip(gun, 2))
        game = login(S.account_id)
        out = lf.equip_item(S(), attach(b, 2, 1, gun))
        game.feed(out)
        self.assertEqual(game.parts(2, gun), {0: a, 1: b})     # a came with the gun (Nov 5)
        self.assertEqual(game.parts(0, gun), {0: a})            # untouched
        self.assertIn(b"\x57", [f[:1] for f in out])           # loadout 1 stepped aside for it

    def test_unused_loadout_plays_as_shown(self):
        """A loadout never set up is the default kit in the lobby, and in the
        match too (it used to play the first loadout set up instead)."""
        gun = next(u for u in items(0, 50) if lf._item_info(u)[1] == 0 and u not in lf.DEFAULT_WEAPONS)
        lf.equip_item(S(), equip(gun, 0))
        lf._set_active_loadout(S.account_id, 4)
        d = {"weapons": [None] * 13, "emotes": [None] * 4, "gear": [None] * 10, "drones": [None] * 3}
        out = lf.apply_equips(d, S.account_id)
        self.assertNotEqual(out["weapons"][0][0][2], gun)
        self.assertIn(out["weapons"][0][0][2], lf.DEFAULT_WEAPONS)

    def test_three_drone_slots(self):
        """55 0B <uid> <slot>: each drone goes in its own slot (Oct 24: only the first drone slot could be changed)."""
        d1, d2, d3 = drone_uids(3)
        for i, uid in enumerate((d1, d2, d3)):
            out = lf.equip_item(S(), b"\x55\x0b" + struct.pack("<QB", uid, i))
            self.assertEqual(out, [b"\x55\x0c" + bytes([i]) + struct.pack("<QQ", uid, uid)])
        saved = [f for f in lf.saved_equips(S.account_id) if f[:2] == b"\x55\x0c"]
        self.assertEqual(sorted((f[2], struct.unpack_from("<Q", f, 3)[0]) for f in saved),
                         [(0, d1), (1, d2), (2, d3)])
        d = {"weapons": [None] * 13, "emotes": [None] * 4, "gear": [None] * 10, "drones": [None] * 3}
        out = lf.apply_equips(d, S.account_id)
        self.assertEqual([r[2] for r in out["drones"]], [d1, d2, d3])
        # an old client sending no slot byte still lands in slot 0 (and the
        # slot that had it takes slot 0's old drone: one drone, one slot)
        lf.equip_item(S(), b"\x55\x0b" + struct.pack("<Q", d3))
        out = lf.apply_equips(d, S.account_id)
        self.assertEqual([r[2] for r in out["drones"]], [d3, d2, d1])

    def test_old_shared_parts_still_apply(self):
        gun = primary()
        a, b = items(lf.ATTACHMENT_TYPE)
        old = lf._attach_reply(gun, 0, a).hex()
        json.dump({str(S.account_id): {f"att:{gun:x}:0": old}}, open(lf.EQUIP_PATH, "w"))
        self.assertEqual(parts_of(lf.saved_equips(S.account_id, 3), gun), {0: a})
        lf.equip_item(S(), attach(b, 3, 0, gun))
        self.assertEqual(parts_of(lf.saved_equips(S.account_id, 3), gun), {0: b})
        self.assertEqual(parts_of(lf.saved_equips(S.account_id, 4), gun), {0: a})


class CopyLoadout(Base):
    """Nov 5, a player's report. The
    game's Copy Loadout equips the source's guns in the new loadout, then
    re-sends only the parts it thinks are that gun's (a part also on another
    gun it leaves out): the AK-47 came over without its silencer and ammo.
    A gun with no parts of its own in a loadout brings the ones it has where
    the player was (the source of a copy)."""

    def setUp(self):
        super().setUp()
        self.gun = primary()
        self.a, self.b, self.c = parts_of_kinds(3)
        lf.equip_item(S(), equip(self.gun, 0))
        for slot, att in ((0, self.a), (1, self.b), (2, self.c)):
            lf.equip_item(S(), attach(att, 0, slot, self.gun))

    def test_a_copied_gun_brings_its_parts(self):
        game = login(S.account_id)
        game.feed(lf.equip_item(S(), equip(self.gun, 1)))
        game.feed(lf.equip_item(S(), attach(self.a, 1, 0, self.gun)))     # all the game re-sends
        want = {0: self.a, 1: self.b, 2: self.c}
        self.assertEqual(parts_of(lf.saved_equips(S.account_id, 1), self.gun), want)
        self.assertEqual(game.parts(1, self.gun), want)                   # shown on the copy
        self.assertEqual(game.parts(0, self.gun), want)                   # the source as it was

    def test_the_copy_comes_from_the_loadout_the_player_was_on(self):
        lf.equip_item(S(), equip(self.gun, 2))                            # copied from 0: a, b, c
        lf.equip_item(S(), attach(self.c, 2, 0, self.gun))
        lf.equip_item(S(), equip(self.gun, 2))                            # on loadout 2 now
        lf.equip_item(S(), equip(self.gun, 5))
        self.assertEqual(parts_of(lf.saved_equips(S.account_id, 5), self.gun),
                         parts_of(lf.saved_equips(S.account_id, 2), self.gun))
        self.assertEqual(parts_of(lf.saved_equips(S.account_id, 5), self.gun)[0], self.c)

    def test_a_loadout_keeps_its_own_parts(self):
        lf.equip_item(S(), attach(self.c, 3, 0, self.gun))                # loadout 3: its own
        lf.equip_item(S(), equip(self.gun, 3))
        self.assertEqual(parts_of(lf.saved_equips(S.account_id, 3), self.gun), {0: self.c})

    def test_then_each_loadout_changes_on_its_own(self):
        lf.equip_item(S(), equip(self.gun, 1))
        lf.equip_item(S(), attach(self.c, 1, 0, self.gun))
        self.assertEqual(parts_of(lf.saved_equips(S.account_id, 1), self.gun)[0], self.c)
        self.assertEqual(parts_of(lf.saved_equips(S.account_id, 0), self.gun)[0], self.a)

    def test_a_gun_nowhere_else_comes_bare(self):
        other = items(lf.WEAPON_TYPE, 40)[-1]
        lf.equip_item(S(), equip(other, 4))
        self.assertEqual(parts_of(lf.saved_equips(S.account_id, 4), other), {})


@unittest.skipUnless(REPLAY.exists(), "needs the recorded replay")
class RecordedItems(Base):
    def setUp(self):
        super().setUp()
        self.replay = lf.REPLAY_PATH
        lf.REPLAY_PATH = str(REPLAY)

    def tearDown(self):
        lf.REPLAY_PATH = self.replay
        super().tearDown()

    def ours(self):
        uid = lf.canonical_uid(RECORDED_DSR)
        self.assertNotEqual(uid, RECORDED_DSR)
        self.assertEqual(lf._item_info(uid)[:3], (0, 0, 30527))
        return uid

    def test_lobby_sends_no_recorded_items(self):
        frames = lf.lobby_data(S.account_id)
        self.assertFalse([f for f in frames if f[0] == 0xB7])
        self.assertFalse([f for f in frames if struct.pack("<Q", RECORDED_DSR) in f])

    def test_equipping_a_recorded_uid_stores_ours(self):
        ours = self.ours()
        out = lf.equip_item(S(), equip(RECORDED_DSR, 1))
        self.assertEqual(struct.unpack_from("<Q", out[0], 4)[0], ours)
        saved = json.load(open(lf.EQUIP_PATH))[str(S.account_id)]
        self.assertIn("1:0:0", saved)

    def test_saved_recorded_uid_is_migrated(self):
        ours = self.ours()
        a = items(lf.ATTACHMENT_TYPE)[0]
        rec = lf._equip_reply(0, 1, 0xFF, RECORDED_DSR).hex()
        att = lf._attach_reply(RECORDED_DSR, 0, a).hex()
        json.dump({"_active": {str(S.account_id): 1},
                   str(S.account_id): {"1:-1:255": rec, f"att:{RECORDED_DSR:x}:0": att}},
                  open(lf.EQUIP_PATH, "w"))
        lf._migrate_recorded_equips()
        saved = json.load(open(lf.EQUIP_PATH))[str(S.account_id)]
        self.assertEqual(set(saved), {"1:0:0", f"att:{ours:x}:0"})
        d = {"weapons": [None] * 13, "emotes": [None] * 4, "gear": [None] * 10, "drones": [None] * 3}
        w0 = lf.apply_equips(d, S.account_id)["weapons"][0]
        self.assertEqual(w0[0][2], ours)            # not the default AK-12
        self.assertEqual(w0[2][0][2], a)


if __name__ == "__main__":
    unittest.main()


class RemoveEquip(Base):
    """Copy class (Oct 24, the owner): the game also sends RemoveEquipItem 57
    (u8 type, u64 uid, u8 loadout, u8 slot) and waits for 57 <uid> <slot>."""

    def test_removed_from_that_loadout_only(self):
        g1 = items(8, 1)[0]
        lf.equip_item(S(), equip(g1, 0))
        lf.equip_item(S(), equip(g1, 3))
        out = lf.remove_equip(S(), b"\x57\x08" + struct.pack("<QBB", g1, 0, 1))
        self.assertEqual(out, [b"\x57" + struct.pack("<QB", g1, 1)])
        saved = json.load(open(lf.EQUIP_PATH))[str(S.account_id)]
        los = sorted(bytes.fromhex(v)[2] for k, v in saved.items() if k[:1].isdigit()
                     and struct.unpack_from("<Q", bytes.fromhex(v), 4)[0] == g1)
        self.assertEqual(los, [3])


class CustomCharacterGear(Base):
    """The Custom Robot with no outfit parts spawned with no gun on screen
    (Oct 24)."""

    def uid(self, item):
        from sightline_dev import progress
        return lf._ITEM_UID_BASE + progress.data()["positions"][str(item)]

    def block(self, char_item, lo=1):
        lf.equip_item(S(), equip(self.uid(char_item), lo))
        lf._set_active_loadout(S.account_id, lo)
        d = {"char": None, "weapons": [None] * 13, "emotes": [None] * 4, "gear": [None] * 10,
             "drones": [None] * 3, "x1": [None] * 3}
        return lf.apply_equips(d, S.account_id)

    def test_the_robot_gets_its_parts(self):
        out = self.block(6531)
        self.assertEqual(out["char"][:2], (3001, 6531))
        got = {i: g[:2] for i, g in enumerate(out["gear"]) if g}
        # the "Robot basic" head, upper body, hands and lower body (Nov 2,
        # they were the female Diver top and pants on a robot head)
        self.assertEqual(got, {0: (1105, 16205), 4: (4086, 16206), 5: (5055, 16208), 8: (8085, 16207)})

    def test_a_male_part_comes_off_the_robot(self):
        lf.equip_item(S(), equip(self.uid(16291), 1))        # body_4089, a robot body
        out = self.block(6531)
        self.assertEqual(out["gear"][4][1], 16291)
        # the lobby refuses a male body on the robot (Dec 9: _gear_gender_ok)
        self.assertEqual(lf.equip_item(S(), equip(self.uid(15003), 1)), [])
        self.assertEqual(self.block(6531)["gear"][4][1], 16291)
        # one put on with the check off (or saved before it) comes off in the match
        ms = lf.match_settings
        lf.match_settings = lambda: {**ms(), "gear_gender_check": False}
        try:
            lf.equip_item(S(), equip(self.uid(15003), 1))    # body_bf, a male body
            out = self.block(6531)
        finally:
            lf.match_settings = ms
        self.assertEqual(out["gear"][4][1], 16206)          # the male body went: the robot's basic one

    def test_a_female_part_comes_off_the_robot(self):
        # Nov 2, (a player): the female Agent suit top stayed on a
        # robot that had worn it as the female character
        lf.equip_item(S(), equip(self.uid(16176), 1))        # body_4064, female agent suit top
        out = self.block(6531)
        self.assertEqual(out["gear"][4][1], 16206)
        out = self.block(6501)                               # the female character keeps it
        self.assertEqual(out["gear"][4][1], 16176)

    def test_parts_for_anyone_stay_off_the_robot(self):
        # Nov 9, a player: a helmet (gear slot 1) on the robot can't be
        # taken off again, its outfit menu has no helmet slot; it doesn't
        # carry over onto the robot any more (it was kept, Nov 2)
        lf.equip_item(S(), equip(self.uid(15012), 1))        # OCI cyborg helmet, gender 0
        out = self.block(6531)
        self.assertIsNone(out["gear"][1])

    def test_the_female_custom_character_gets_her_basic_set(self):
        out = self.block(6501)
        got = {i: g[1] for i, g in enumerate(out["gear"]) if g}
        # basic face, tied hair, shirt, tactical gloves, jeans: what the
        # official female character wore most (was a Halloween skeleton top
        # and gloves with Ghillie suit pants)
        self.assertEqual(got, {0: 16019, 1: 16001, 4: 16002, 5: 15018, 8: 16003})

    def test_every_default_part_fits_its_character(self):
        with open(lf.CUSTOM_GEAR_PATH, encoding="utf-8") as fh:
            data = json.load(fh)
        for char, slots in data["defaults"].items():
            for slot, item in slots.items():
                self.assertIn(int(data["item_gender"].get(str(item), 0)), data["genders"][char], (char, item))

    def test_the_male_custom_character_keeps_his_own(self):
        lf.equip_item(S(), equip(self.uid(15112), 1))        # another male body
        out = self.block(6500)
        self.assertEqual(out["gear"][4][1], 15112)
        self.assertEqual(out["gear"][0][1], 15023)          # head_default filled in

    def test_named_characters_are_left_alone(self):
        out = self.block(6502)                               # Valerie Kalafanova
        self.assertEqual(out["gear"], [None] * 10)


def attachment_of_slot(aslot, skip=(), gun=None):
    """An attachment item whose accessory slot (attach_info) is aslot (one
    the gun can take, when a gun is given)."""
    for uid in items(lf.ATTACHMENT_TYPE, 2000):
        if (uid not in skip and lf._accessory_slot(uid) == aslot
                and (gun is None or not lf._mount_denied(gun, uid))):
            return uid
    raise AssertionError(f"no attachment for accessory slot {aslot}")


class OnePartOneSlot(Base):
    def test_a_part_moved_to_another_slot_leaves_the_first(self):
        """Oct 24, a player's report"""
        gun = primary()
        a = attachment_of_slot(3)                     # an optic
        b = attachment_of_slot(7)                     # a muzzle
        lf.equip_item(S(), equip(gun, 1))
        lf.equip_item(S(), attach(a, 1, 0, gun))
        lf.equip_item(S(), attach(a, 1, 2, gun))
        self.assertEqual(parts_of(lf.saved_equips(S.account_id, 1), gun), {2: a})
        lf.equip_item(S(), attach(b, 1, 0, gun))
        self.assertEqual(parts_of(lf.saved_equips(S.account_id, 1), gun), {0: b, 2: a})
        lf.equip_item(S(), equip(gun, 3))
        lf.equip_item(S(), attach(a, 3, 0, gun))                  # another loadout: its own
        self.assertEqual(parts_of(lf.saved_equips(S.account_id, 1), gun), {0: b, 2: a})

    def test_a_second_optic_replaces_the_first(self):
        """Oct 25, a player: two optics on one gun (only the last could be
        used), or two magazines whose bonuses stacked."""
        gun = primary()
        holo = attachment_of_slot(3)
        acog = attachment_of_slot(3, skip={holo})
        mag = attachment_of_slot(2, gun=gun)          # a magazine this gun takes
        lf.equip_item(S(), equip(gun, 1))
        lf.equip_item(S(), attach(holo, 1, 0, gun))
        lf.equip_item(S(), attach(mag, 1, 1, gun))
        out = lf.equip_item(S(), attach(acog, 1, 3, gun))
        # it goes in the optic's slot, and the game is told so
        told = next(f for f in out if f[:1] == b"\x56" and struct.unpack_from("<Q", f, 10)[0] == acog)
        self.assertEqual(struct.unpack_from("<QBQ", told, 1), (gun, 0, acog))
        self.assertEqual(parts_of(lf.saved_equips(S.account_id, 1), gun), {0: acog, 1: mag})

    def test_old_saved_doubles_count_once_in_the_match(self):
        gun = primary()
        holo = attachment_of_slot(3)
        acog = attachment_of_slot(3, skip={holo})
        lf.equip_item(S(), equip(gun, 1))
        lf.equip_item(S(), attach(holo, 1, 0, gun))
        # saved before the rule: an optic in slot 0 and another in slot 3
        data = json.load(open(lf.EQUIP_PATH))
        data[str(S.account_id)][f"att:1:{gun:x}:3"] = lf._attach_reply(gun, 3, acog).hex()
        json.dump(data, open(lf.EQUIP_PATH, "w"))
        lf._set_active_loadout(S.account_id, 1)
        d = lf.apply_equips({"char": None, "weapons": [None] * 13, "emotes": [None] * 4, "gear": [None] * 10,
                             "drones": [None] * 3, "x1": [None] * 3}, S.account_id)
        w = next(w for w in d["weapons"] if w and w[0] and w[0][2] == gun)
        optics = [r for r in w[2] if r and lf._accessory_slot(r[2]) == 3]
        self.assertEqual(len(optics), 1)


def drone_uids(n=None, kind=0):
    """The first item of each drone of one kind (0 Tactical, as the
    recording's set; 1 Offensive): a set is all one kind."""
    slots = json.load(open(lf.UNLOCK_SLOTS_PATH))["slots"]
    out, seen = [], set()
    for i, x in enumerate(slots):
        if len(x) == 4 and x[0] == lf.DRONE_TYPE and x[3] not in seen:
            seen.add(x[3])
            u = lf._ITEM_UID_BASE + i
            if u not in lf.locked_uids() and lf._drone_attack(u) == kind:
                out.append(u)
    return out[:n] if n else out


def drones_shown(frames):
    return {f[2]: struct.unpack_from("<Q", f, 3)[0] for f in frames if f[:2] == b"\x55\x0c"}


@unittest.skipUnless(REPLAY.exists(), "needs the recorded replay")
class OneDroneOneSlot(Base):
    """Oct 26, a player: the same drone could go in two or three slots. In the
    official recordings no loadout ever had a drone twice."""

    def setUp(self):
        super().setUp()
        self.replay = lf.REPLAY_PATH
        lf.REPLAY_PATH = str(REPLAY)

    def tearDown(self):
        lf.REPLAY_PATH = self.replay
        super().tearDown()

    def put(self, uid, slot):
        return lf.equip_item(S(), b"\x55\x0b" + struct.pack("<QB", uid, slot))

    def match_drones(self):
        d = {"weapons": [None] * 13, "emotes": [None] * 4, "gear": [None] * 10,
             "drones": [lf._ref_for(u) for u in lf._recorded_drone_uids()]}
        return [lf._drone_base(r[2]) for r in lf.apply_equips(d, S.account_id)["drones"]]

    def test_a_drone_put_in_a_second_slot_swaps_the_two(self):
        rec = set(lf._recorded_drone_uids())
        a, b, c = [u for u in drone_uids() if u not in rec][:3]
        for i, u in enumerate((a, b, c)):
            self.put(u, i)
        out = self.put(a, 2)                         # a again, in slot 2
        self.assertEqual(drones_shown(out), {2: a, 0: c})    # slot 0 takes slot 2's old drone
        self.assertEqual(drones_shown(lf.saved_equips(S.account_id)), {0: c, 1: b, 2: a})
        self.assertEqual(self.match_drones(), [lf._drone_base(u) for u in (c, b, a)])

    def test_variants_of_one_drone_count_as_that_drone(self):
        slots = json.load(open(lf.UNLOCK_SLOTS_PATH))["slots"]
        by_drone = {}
        for i, x in enumerate(slots):
            if len(x) == 4 and x[0] == lf.DRONE_TYPE:
                by_drone.setdefault(x[3], []).append(lf._ITEM_UID_BASE + i)
        v1, v2 = next(v for v in by_drone.values() if len(v) >= 2)[:2]
        self.put(v1, 0)
        self.put(v2, 1)
        bases = self.match_drones()
        self.assertEqual(len(set(bases)), 3, bases)

    def test_a_drone_the_recording_holds_in_an_unset_slot(self):
        rec = lf._recorded_drone_uids()
        out = self.put(rec[2], 0)                    # slots 1 and 2 never set
        self.assertEqual(drones_shown(out), {0: rec[2], 2: rec[0]})
        self.assertEqual(len(set(self.match_drones())), 3)

    def test_duplicates_saved_before_the_rule_are_fixed(self):
        a, b = [u for u in drone_uids() if u not in lf._recorded_drone_uids()][:2]
        json.dump({str(S.account_id): {f"c:{i}": lf._equip_reply(0x0C, i, 0, u).hex()
                                       for i, u in enumerate((a, a, a))}}, open(lf.EQUIP_PATH, "w"))
        shown = drones_shown(lf.saved_equips(S.account_id))
        self.assertEqual(shown[0], a)
        self.assertEqual(len({lf._drone_base(u) for u in shown.values()}), 3)
        self.assertEqual(len(set(self.match_drones())), 3)
        self.assertEqual(self.put(b, 1)[0], lf._equip_reply(0x0C, 1, 0, b))

    def test_the_same_drone_again_in_its_own_slot_changes_nothing_else(self):
        a, b, c = drone_uids(3)
        for i, u in enumerate((a, b, c)):
            self.put(u, i)
        self.assertEqual(self.put(b, 1), [lf._equip_reply(0x0C, 1, 0, b)])


@unittest.skipUnless(REPLAY.exists(), "needs the recorded replay")
class OneEmoteOneSlot(Base):
    """Nov 1, a player: the same emote in all three slots."""

    def emotes_saved(self):
        out = {}
        for f in lf.saved_equips(S.account_id):
            if f[:2] == b"\x55\x00" and lf._item_kind(struct.unpack_from("<Q", f, 4)[0])[0] == lf.EMOTE_TYPE and f[2] == 3:
                out[f[3]] = struct.unpack_from("<Q", f, 4)[0]
        return out

    def test_an_emote_in_a_second_slot_swaps_the_two(self):
        a, b, c = items(lf.EMOTE_TYPE, 3)
        for i, u in enumerate((a, b, c)):
            lf.equip_item(S(), equip(u, 3, i))
        out = lf.equip_item(S(), equip(a, 3, 2))           # a again, in slot 2
        moved = {f[3]: struct.unpack_from("<Q", f, 4)[0] for f in out if f[:2] == b"\x55\x00"}
        self.assertEqual(moved, {2: a, 0: c})              # slot 0 takes slot 2's old emote
        self.assertEqual(self.emotes_saved(), {0: c, 1: b, 2: a})

    def test_into_an_empty_slot_the_other_takes_a_free_emote(self):
        a, b = items(lf.EMOTE_TYPE, 2)
        lf.equip_item(S(), equip(a, 3, 0))
        lf.equip_item(S(), equip(a, 3, 1))                 # slot 1 was empty
        saved = self.emotes_saved()
        self.assertEqual(saved[1], a)
        self.assertNotEqual(saved[0], a)
        self.assertEqual(len(set(saved.values())), len(saved))


class OneKindPerSet(OneDroneOneSlot):
    """Oct 31, a player: the Metal Reaper in a Tactical set. Every
    official drone set is all Offensive or all Tactical."""

    def kinds(self, frames=None):
        shown = drones_shown(frames if frames is not None else lf.saved_equips(S.account_id))
        return {i: lf._drone_attack(u) for i, u in shown.items()}

    def test_an_offensive_drone_turns_a_tactical_set_over(self):
        a, b, c = drone_uids(3)
        for i, u in enumerate((a, b, c)):
            self.put(u, i)
        reaper = next(u for u in drone_uids(kind=1) if lf._drone_base(u) == 14)
        out = self.put(reaper, 2)
        self.assertEqual(drones_shown(out)[2], reaper)
        self.assertEqual(set(self.kinds(out).values()), {1})        # the game is told of slots 0 and 1 too
        self.assertEqual(self.kinds(), {0: 1, 1: 1, 2: 1})
        bases = self.match_drones()
        self.assertEqual(len(set(bases)), 3)
        self.assertEqual({lf.drones.DRONES[x][3] for x in bases}, {1})

    def test_turning_back_gives_the_last_tactical_set_again(self):
        a, b, c = drone_uids(3)
        for i, u in enumerate((a, b, c)):
            self.put(u, i)
        self.put(drone_uids(kind=1)[0], 0)
        self.put(b, 1)                                              # Tactical again
        self.assertEqual(drones_shown(lf.saved_equips(S.account_id)), {0: a, 1: b, 2: c})

    def test_a_mixed_set_saved_before_the_rule_plays_its_majority_kind(self):
        a, b = drone_uids(2)
        reaper = next(u for u in drone_uids(kind=1) if lf._drone_base(u) == 14)
        json.dump({str(S.account_id): {f"c:{i}": lf._equip_reply(0x0C, i, 0, u).hex()
                                       for i, u in enumerate((a, b, reaper))}}, open(lf.EQUIP_PATH, "w"))
        shown = drones_shown(lf.saved_equips(S.account_id))
        self.assertEqual((shown[0], shown[1]), (a, b))
        self.assertEqual(lf._drone_attack(shown[2]), 0)
        self.assertEqual({lf.drones.DRONES[x][3] for x in self.match_drones()}, {0})

    def test_the_setting_turns_it_off(self):
        a, b, c = drone_uids(3)
        reaper = next(u for u in drone_uids(kind=1) if lf._drone_base(u) == 14)
        saved = lf.match_settings
        lf.match_settings = lambda: {**saved(), "one_drone_kind": False}
        try:
            for i, u in enumerate((a, b, reaper)):
                self.put(u, i)
            self.assertEqual(self.kinds(), {0: 0, 1: 0, 2: 1})
        finally:
            lf.match_settings = saved
