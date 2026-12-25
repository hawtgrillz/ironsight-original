# SPDX-License-Identifier: AGPL-3.0-only
"""Magazine tracking (Oct 25).

Ours sent every SyncBulletCount 9c full, so a kill drop's magazines reloaded
the gun for free. The official server followed each gun's magazine and
reserve from the client's own messages (905 matches): F1 = one round off the
gun in hand, the client's 9c kind 2 = a reload, kind 1 = one round loaded,
and a kill drop gave each gun one magazine more in reserve, keeping the
magazine as it was. Only Ammo Supply killers left drops; anyone could pick
them up.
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
from sightline_dev import matchstate  # noqa: E402
from sightline_dev.testpaths import REPLAY_17 as _REPLAY_17  # noqa: E402

REPLAY = Path(_REPLAY_17)
AK12, TAC_OPS = 1, 181


class S:
    account_id = 93
    launch_id = b"m" * 8


def fire(entity, slot):
    """A client WeaponFire F1 (27 bytes): shooter, muzzle, impact, u32 0, u16 0, u32 slot."""
    return b"\xf1" + struct.pack("<I3h3hIHI", entity, 0, 0, 0, 100, 0, 100, 0, 0, slot)


def client_9c(kind, slot, entity, gun):
    return b"\x9c" + struct.pack("<BBIH", kind, slot, entity, gun)


def counts(msg):
    """(entity, gun, magazine, reserve) of a server 9c."""
    entity, _uid, gun, mag, reserve = struct.unpack_from("<IQHHH", msg, 1)
    return entity, gun, mag, reserve


def perk_uid(perk):
    with open(lf.UNLOCK_SLOTS_PATH) as fh:
        slots = json.load(fh)["slots"]
    return next(lf._ITEM_UID_BASE + i for i, x in enumerate(slots)
                if len(x) == 4 and x[0] == lf.PERK_TYPE and x[3] == perk)


class Capacity(unittest.TestCase):
    def test_base_values_come_from_gun_info(self):
        self.assertEqual(lf.gun_capacity(AK12), (30, 120))

    def test_extended_mags_add_to_the_magazine_not_the_total(self):
        # the game's rule (match_settings ext_mag_whole_reserve false); Dec 1 default: whole spare magazines
        saved = lf.match_settings
        self.addCleanup(setattr, lf, "match_settings", saved)
        lf.match_settings = lambda: {"ext_mag_whole_reserve": False}
        self.assertEqual(lf.gun_capacity(AK12, [(2, 0, 0)]), (40, 120))
        self.assertEqual(lf.gun_capacity(AK12, [None, (24, 0, 0)]), (35, 120))
        self.assertEqual(lf.gun_capacity(AK12, [(45, 0, 0)]), (39, 120))
        lf.match_settings = lambda: {}
        self.assertEqual(lf.gun_capacity(AK12, [(2, 0, 0)]), (40, 120))
        self.assertEqual(lf.gun_capacity(AK12, [None, (24, 0, 0)]), (35, 140))
        self.assertEqual(lf.gun_capacity(AK12, [(45, 0, 0)]), (39, 156))

    def test_pistol_extended_mags_use_the_guns_own_numbers(self):
        cap, total, ex_mag, ex_total, _t = lf._gun_ammo_info(TAC_OPS)
        self.assertEqual(lf.gun_capacity(TAC_OPS, [(lf.PISTOL_EXT_MAG, 0, 0)]), (ex_mag, ex_total))   # 10 + 20, whole
        self.assertEqual(lf.gun_capacity(TAC_OPS), (cap, total))


@unittest.skipUnless(REPLAY.exists(), "needs the recorded replay")
class Tracking(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.saved = lf.EQUIP_PATH, lf.REPLAY_PATH, lf.match_settings
        lf.EQUIP_PATH = os.path.join(self.tmp.name, "equips.json")
        lf.REPLAY_PATH = str(REPLAY)
        self.settings = {}
        lf.match_settings = lambda: dict(self.settings)
        matchstate.MATCH.players.clear()
        lf.bots._PLAYERS.clear()
        self.sent = []
        self.addCleanup(setattr, lf, "_broadcast", lf._broadcast)
        lf._broadcast = self.sent.extend
        self.player, _ = matchstate.MATCH.join(S.launch_id, S.account_id, "m", None)
        self.ent = self.player.entity
        self.addCleanup(matchstate.MATCH.players.clear)
        self.addCleanup(lf.bots._PLAYERS.clear)
        self.addCleanup(setattr, lf.bots, "DROPS", lf.bots.DROPS)
        lf.bots.DROPS = True
        lf.bots.reset_player(self.ent)
        lf.bots._PLAYERS[self.ent].update(pos=[0.0, 0.0, 0.0], team=1)
        lf.ammo_weapon_change(self.ent, 0)

    def tearDown(self):
        lf.EQUIP_PATH, lf.REPLAY_PATH, lf.match_settings = self.saved
        self.tmp.cleanup()

    def gun(self, slot):
        return list(lf._ammo_state(self.ent)[slot][:4])

    def shoot(self, n, slot=0):
        for _ in range(n):
            lf.ammo_fired(self.ent, fire(self.ent, slot))

    def drop_and_take(self):
        b1 = lf.bots.kill_drop(0x2001, self.ent, pos=[10.0, 0.0, 10.0])[0]
        obj = struct.unpack_from("<I", b1, 14)[0]
        session = type("Sess", (), {"launch_id": S.launch_id, "account_id": S.account_id})()
        return lf.pickup(session, b"\xb3" + struct.pack("<I", obj))

    def test_a_life_starts_full(self):
        self.assertEqual(self.gun(0)[2:], [30, 90])
        self.assertEqual(counts(lf._ammo_of(self.ent, 0))[2:], (30, 90))

    def test_each_shot_takes_one_round_off_the_gun_in_hand(self):
        self.shoot(7)
        self.assertEqual(self.gun(0)[2:], [23, 90])
        self.assertEqual(self.gun(1)[2:], [7, 21])
        lf.ammo_weapon_change(self.ent, 1)
        self.shoot(2, slot=1)
        self.assertEqual(self.gun(1)[2:], [5, 21])
        self.assertEqual(self.gun(0)[2:], [23, 90])

    def test_a_shot_for_another_slot_is_not_counted(self):
        self.shoot(3, slot=1)          # the gun in hand is slot 0
        self.assertEqual(self.gun(0)[2:], [30, 90])

    def test_a_shot_handled_just_after_a_quick_switch_counts_for_the_gun_that_fired(self):
        # Nov 7, a player: a sniper shot (F1 over UDP) and the
        # quick switch after it (85 over TCP) came in the other order, the
        # shot wasn't taken off, and back on the DSR the magazine was full
        lf.ammo_weapon_change(self.ent, 1)
        lf.ammo_weapon_change(self.ent, 1)     # the relay and the echo both see the 85
        self.shoot(1, slot=0)
        self.assertEqual(self.gun(0)[2:], [29, 90])
        self.assertEqual(self.gun(1)[2:], [7, 21])
        lf.ammo_weapon_change(self.ent, 0)
        self.assertEqual(counts(lf._ammo_of(self.ent, 0))[2:], (29, 90))

    def test_a_shot_for_the_last_gun_long_after_the_switch_is_not_counted(self):
        lf.ammo_weapon_change(self.ent, 1)
        p = lf.bots._PLAYERS[self.ent]
        p["ammo_prev"] = (p["ammo_prev"][0], p["ammo_prev"][1] - lf.AMMO_SWITCH_GRACE_SECONDS - 1)
        self.shoot(1, slot=0)
        self.assertEqual(self.gun(0)[2:], [30, 90])

    def test_the_switch_grace_is_a_setting_away(self):
        self.settings["ammo_switch_grace"] = False
        lf.ammo_weapon_change(self.ent, 1)
        self.shoot(1, slot=0)
        self.assertEqual(self.gun(0)[2:], [30, 90])

    def test_someone_elses_shot_is_not_counted(self):
        lf.ammo_fired(self.ent, fire(self.ent + 1, 0))
        self.assertEqual(self.gun(0)[2:], [30, 90])

    def test_a_reload_fills_the_magazine_from_the_reserve(self):
        self.shoot(12)
        lf.ammo_client_sync(self.ent, client_9c(2, 0, self.ent, AK12))
        self.assertEqual(self.gun(0)[2:], [30, 78])

    def test_reload_resync_for_a_bigger_magazine(self):
        # Nov 19, a player: an extended P30 (20) reloaded to 15 in their game
        pushed = []
        self.addCleanup(setattr, lf, "_push_tcp", lf._push_tcp)
        lf._push_tcp = lambda p, msgs: pushed.extend(msgs)
        a = lf._ammo_state(self.ent)[0]
        a[2], a[3], a[4], a[5] = 40, 80, 40, 120          # a 40-round magazine on a 30-round gun
        self.shoot(12)
        lf.ammo_client_sync(self.ent, client_9c(2, 0, self.ent, AK12), self.player)
        self.assertEqual(pushed, [])                       # off by default
        self.shoot(5)
        self.settings["reload_resync_mag"] = True
        lf.ammo_client_sync(self.ent, client_9c(2, 0, self.ent, AK12), self.player)
        self.assertEqual([counts(m) for m in pushed], [(self.ent, AK12, 40, 63)])
        pushed.clear()
        a[4], a[5] = 30, 90                                # the gun's own magazine: nothing to fix
        self.shoot(3)
        lf.ammo_client_sync(self.ent, client_9c(2, 0, self.ent, AK12), self.player)
        self.assertEqual(pushed, [])

    def test_one_round_loaded(self):
        self.shoot(3)
        lf.ammo_client_sync(self.ent, client_9c(1, 0, self.ent, AK12))
        self.assertEqual(self.gun(0)[2:], [28, 89])

    def test_a_missed_shot_9c_is_not_counted_twice(self):
        self.shoot(1)
        lf.ammo_client_sync(self.ent, client_9c(0, 0, self.ent, AK12))
        self.assertEqual(self.gun(0)[2:], [29, 90])

    def test_a_lost_reload_is_made_up_when_the_next_shot_comes(self):
        self.shoot(30)
        self.assertEqual(self.gun(0)[2:], [0, 90])
        self.shoot(1)
        self.assertEqual(self.gun(0)[2:], [29, 60])

    def test_an_empty_gun_stays_empty(self):
        self.shoot(30)
        lf.ammo_client_sync(self.ent, client_9c(2, 0, self.ent, AK12))
        self.shoot(30)
        lf.ammo_client_sync(self.ent, client_9c(2, 0, self.ent, AK12))
        self.shoot(30)
        lf.ammo_client_sync(self.ent, client_9c(2, 0, self.ent, AK12))
        self.shoot(30)
        self.assertEqual(self.gun(0)[2:], [0, 0])
        self.shoot(5)
        self.assertEqual(self.gun(0)[2:], [0, 0])

    def test_a_drop_adds_a_magazine_to_the_reserve_and_keeps_the_magazine(self):
        self.shoot(40)                       # 30 shots, a missed reload, 10 more: 20 / 60
        self.assertEqual(self.gun(0)[2:], [20, 60])
        out = self.drop_and_take()
        self.assertEqual(out, [])
        refill = [counts(m) for m in self.sent if m[:1] == b"\x9c"]
        self.assertIn((self.ent, AK12, 20, 90), refill)       # min(60 + 30, 120 - 20)
        self.assertIn((self.ent, TAC_OPS, 7, 21), refill)     # full, but sent along with it
        self.assertEqual(self.gun(0)[2:], [20, 90])

    def test_the_reserve_never_goes_past_max_ammo(self):
        self.shoot(5)
        self.drop_and_take()
        self.assertEqual(self.gun(0)[2:], [25, 95])

    def test_full_guns_get_no_9c(self):
        self.drop_and_take()
        self.assertEqual([m for m in self.sent if m[:1] == b"\x9c"], [])

    def test_anyone_can_pick_a_drop_up(self):
        self.assertNotIn(lf.AMMO_SUPPLY_PERK, lf._perks_of(S.account_id))
        self.shoot(10)
        self.drop_and_take()
        self.assertIn((self.ent, AK12, 20, 100), [counts(m) for m in self.sent if m[:1] == b"\x9c"])

    def test_the_next_life_is_full_again(self):
        self.shoot(10)
        lf.bots.reset_player(self.ent)
        self.assertEqual(self.gun(0)[2:], [30, 90])

    def test_others_see_the_tracked_counts_after_a_change_of_weapon(self):
        self.shoot(4)
        self.assertEqual(counts(lf._ammo_of(self.ent, 0))[2:], (26, 90))

    def test_a_grenade_throw_takes_one_off_that_gun(self):
        frag = self.gun(2)[0]
        throw = b"\x9b\x00" + struct.pack("<IH", self.ent, frag) + bytes(56)
        lf.ammo_thrown(self.ent, throw)
        self.assertEqual(self.gun(2)[2], 0)

    def test_a_snowball_throw_comes_out_of_the_spares(self):
        # Nov 10, a player's report: 1 in hand, 250 spare (magazine_type 4)
        st = lf._ammo_state(self.ent)
        st[2] = [lf.SNOWBALL_GUN, 0, 1, 249, 1, 250]
        throw = b"\x9b\x00" + struct.pack("<IH", self.ent, lf.SNOWBALL_GUN) + bytes(56)
        lf.ammo_thrown(self.ent, throw)
        self.assertEqual(self.gun(2)[2:4], [1, 248])
        self.assertEqual(counts(lf._ammo_of(self.ent, 2))[2:], (1, 248))
        st[2][3] = 0                                         # the last one: the hand empties
        lf.ammo_thrown(self.ent, throw)
        self.assertEqual(self.gun(2)[2:4], [0, 0])

    def test_refill_ammo_puts_a_grenade_back_and_keeps_the_reserve_full(self):
        """Nov 12, a player's report: "refill_ammo"."""
        pushed = []
        self.addCleanup(setattr, lf, "_push_tcp", lf._push_tcp)
        lf._push_tcp = lambda player, msgs: pushed.extend(msgs)
        frag = self.gun(2)[0]
        throw = b"\x9b\x00" + struct.pack("<IH", self.ent, frag) + bytes(56)
        lf.ammo_thrown(self.ent, throw)
        lf._refill_after(self.player, throw, thrown=True)
        self.assertEqual(pushed, [])                         # off by default
        self.settings["refill_ammo"] = True
        lf._refill_after(self.player, throw, thrown=True)
        self.assertEqual(self.gun(2)[2], 1)
        self.assertEqual(pushed[-1][:1], b"\x9c")
        self.assertEqual(struct.unpack_from("<IQHHH", pushed[-1], 1)[2:], (frag, 1, 0))
        # a gun: the reserve back to full once it's under a magazine
        st = lf._ammo_state(self.ent)
        st[0][3] = 20
        lf._refill_after(self.player, fire(self.ent, 0), thrown=False)
        self.assertEqual(self.gun(0)[3], 90)
        n = len(pushed)
        lf._refill_after(self.player, fire(self.ent, 0), thrown=False)
        self.assertEqual(len(pushed), n)                     # full: nothing sent

    def test_refill_ammo_keeps_knives_picked_back_up(self):
        """Nov 15, a player's report: two knives picked back up made their game's count 3, and the
        refill after the next throw put it at the slot's own 1."""
        pushed = []
        self.addCleanup(setattr, lf, "_push_tcp", lf._push_tcp)
        lf._push_tcp = lambda player, msgs: pushed.extend(msgs)
        self.settings["refill_ammo"] = True
        st = lf._ammo_state(self.ent)
        st[2] = [226, 0, 1, 0, 1, 1]                          # THROWING_KNIFE: 1 of 1
        lf.ammo_own_item(self.ent, 226)
        lf.ammo_own_item(self.ent, 226)
        self.assertEqual(st[2][2], 3)
        throw = b"\x9b\x00" + struct.pack("<IH", self.ent, 226) + bytes(56)
        lf.ammo_thrown(self.ent, throw)
        lf._refill_after(self.player, throw, thrown=True)
        self.assertEqual(struct.unpack_from("<IQHHH", pushed[-1], 1)[2:], (226, 3, 0))
        self.settings["refill_ammo"] = False                  # elsewhere: the slot's own cap
        st[2] = [226, 0, 1, 0, 1, 1]
        lf.ammo_own_item(self.ent, 226)
        self.assertEqual(st[2][2], 1)

    def test_refill_ammo_leaves_a_crossbows_reload_to_the_game(self):
        """Nov 12, players: with the magazine full again
        right after the shot, the crossbow's reload put in an invisible
        bolt. A gun reloaded after each shot gets its reserve back only."""
        pushed = []
        self.addCleanup(setattr, lf, "_push_tcp", lf._push_tcp)
        lf._push_tcp = lambda player, msgs: pushed.extend(msgs)
        self.settings["refill_ammo"] = True
        st = lf._ammo_state(self.ent)
        st[7] = [194, 0, 1, 3, 1, 5]                         # CROSSBOW: 1 in, 3 left of 5
        shot = b"\x9b\x00" + struct.pack("<IH", self.ent, 194) + bytes(56)
        lf.ammo_thrown(self.ent, shot)
        lf._refill_after(self.player, shot, thrown=True)
        self.assertEqual(st[7][2:4], [0, 4])                 # magazine empty, reserve full
        self.assertEqual(struct.unpack_from("<IQHHH", pushed[-1], 1)[2:], (194, 0, 4))
        st[7][2:4] = [1, 3]                                  # the game's reload
        n = len(pushed)
        lf.ammo_thrown(self.ent, shot)
        st[7][3] = 4
        lf._refill_after(self.player, shot, thrown=True)
        self.assertEqual(len(pushed), n)                     # reserve full: nothing to send
        self.assertEqual(st[7][2], 0)

    def test_tracking_can_be_switched_off(self):
        self.settings["ammo_tracking"] = False
        self.assertIsNone(lf._ammo_state(self.ent))
        self.assertEqual(counts(lf._ammo_of(self.ent, 0))[2:], (30, 90))


class BoltPickup(unittest.TestCase):
    """Own items picked back up (ammo_own_item), no replay needed."""

    def setUp(self):
        self.saved = lf.match_settings
        self.settings = {}
        lf.match_settings = lambda: dict(self.settings)
        self.ent = 0x2FF1
        self.addCleanup(lf.bots._PLAYERS.pop, self.ent, None)
        lf.bots._PLAYERS[self.ent] = {"ammo": {}}

    def tearDown(self):
        lf.match_settings = self.saved

    def test_a_bolt_picked_back_up_goes_to_the_reserve(self):
        """Nov 18, a player: a report. Their game puts a bolt picked back up
        in the reserve and loads it with its own 9c kind 1; ours put it in
        the empty magazine, so the next kill drop's 9c said 1 loaded in the
        middle of the game's reload."""
        st = lf._ammo_state(self.ent)
        st[7] = [194, 0, 0, 2, 1, 5]                         # CROSSBOW: empty, 2 left of 5
        lf.ammo_own_item(self.ent, 194)
        self.assertEqual(st[7][2:4], [0, 3])                 # in the reserve
        lf.ammo_client_sync(self.ent, b"\x9c\x01\x07" + struct.pack("<IH", self.ent, 194))
        self.assertEqual(st[7][2:4], [1, 2])                 # the game's load takes it from there
        lf.ammo_own_item(self.ent, 194)
        self.assertEqual(st[7][2:4], [1, 3])
        st[7][2:4] = [1, 4]
        lf.ammo_own_item(self.ent, 194)                      # all 5: nothing more
        self.assertEqual(st[7][2:4], [1, 4])
        self.settings["bolt_to_reserve"] = False             # the old way
        st[7][2:4] = [0, 2]
        lf.ammo_own_item(self.ent, 194)
        self.assertEqual(st[7][2:4], [1, 2])
        st[2] = [226, 0, 0, 0, 1, 1]                         # a throwing knife still goes to the hand
        lf.ammo_own_item(self.ent, 226)
        self.assertEqual(st[2][2:4], [1, 0])


@unittest.skipUnless(REPLAY.exists(), "needs the recorded replay")
class DropsNeedThePerk(unittest.TestCase):
    """Officially only kills by an Ammo Supply player left a magazine drop."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.saved = lf.EQUIP_PATH, lf.REPLAY_PATH, lf.match_settings
        lf.EQUIP_PATH = os.path.join(self.tmp.name, "equips.json")
        lf.REPLAY_PATH = str(REPLAY)
        self.settings = {}
        lf.match_settings = lambda: dict(self.settings)
        matchstate.MATCH.players.clear()
        self.player, _ = matchstate.MATCH.join(S.launch_id, S.account_id, "m", None)
        self.addCleanup(matchstate.MATCH.players.clear)

    def tearDown(self):
        lf.EQUIP_PATH, lf.REPLAY_PATH, lf.match_settings = self.saved
        self.tmp.cleanup()

    def test_without_the_perk_no_drop(self):
        self.assertFalse(lf.drops_magazines(self.player.entity))
        self.assertFalse(lf.bots._killer_drops(self.player.entity))

    def test_with_the_perk_a_drop(self):
        lf.equip_item(S(), b"\x55\x00" + struct.pack("<QBBQ", perk_uid(lf.AMMO_SUPPLY_PERK), 0, 0xFF, 0))
        lf._set_active_loadout(S.account_id, 0)
        self.assertTrue(lf.drops_magazines(self.player.entity))

    def test_the_old_way_is_a_setting_away(self):
        self.settings["drops_need_perk"] = False
        self.assertTrue(lf.drops_magazines(self.player.entity))

    def test_nobody_leaves_none(self):
        self.assertFalse(lf.drops_magazines(0))

    def test_pistol_and_shotgun_modes_drop_on_every_kill(self):
        # Nov 3, official replays (a player's Pistol Match CTF among them): a
        # magazine on every kill in 64, 67, 68 and 70, perk or not
        saved = dict(lf._match_mode)
        self.addCleanup(lambda: (lf._match_mode.clear(), lf._match_mode.update(saved)))
        for mode, drops in ((68, True), (64, True), (67, True), (70, True), (1, False), (53, False)):
            lf._match_mode[S.launch_id] = mode
            self.assertEqual(lf.drops_magazines(self.player.entity), drops, mode)


if __name__ == "__main__":
    unittest.main()
