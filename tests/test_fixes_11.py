# SPDX-License-Identifier: AGPL-3.0-only
"""A player's test server asks of Dec 17: the Ballistic Shield's ammo type on its handgun
("shield_pistol_ammo"), Battle Royale bots arming from the players' loot pool ("loot_gun_pool"), more EMP ammo in
Cyborg ("cyborg_max_ammo_extra") and EMP blasts on cyborgs hurting like Rocket Battle's launcher
("cyborg_emp_damage_like"). Unset, everything is as before."""
import os
import random
import struct
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import brm, cyborg  # noqa: E402
from sightline_dev import login_flow as lf  # noqa: E402

bots = lf.bots
SHIELD, SHIELD_PISTOL, DEAGLE = 209, 210, 185
FMJ, AP, SP, EMP, MAGNUM = 101, 102, 103, 105, 106
EMP_LAUNCHER, EMP_MSGL, EMP_GRENADE, ROCKET_BATTLE = 198, 205, 237, 249


class Base(unittest.TestCase):
    def setUp(self):
        self.settings = {}
        p = mock.patch.object(lf, "match_settings", lambda: self.settings)
        p.start()
        self.addCleanup(p.stop)


def weapons(shield_parts=(), secondary=None, pistol=SHIELD_PISTOL):
    w = [None] * 13
    parts = [(a, 0, 0) for a in shield_parts]
    w[0] = [(SHIELD, 2016, 0), 1, parts + [None] * (5 - len(parts))]
    w[1] = secondary
    w[4] = [(197, 0xFFFF, 0), 0, []]
    w[12] = [(pistol, 2017, 0), 0, []]
    return w


class ShieldAmmo(Base):
    def attach(self, w, gun=SHIELD_PISTOL):
        with mock.patch.object(lf, "parse_loadout_block", lambda b, o: ({"weapons": w}, 0)), \
                mock.patch.object(lf, "loadout_block", lambda aid: b""):
            return lf._block_attachments(b"", gun), lf._attach_in_loadout(1, gun)

    def test_unset_the_handgun_has_nothing(self):
        self.assertEqual(self.attach(weapons([MAGNUM, 3])), ([], []))

    def test_the_shield_s_ammo_type_reaches_its_handgun(self):
        self.settings["shield_pistol_ammo"] = True
        for ammo in (FMJ, AP, SP, EMP, MAGNUM):
            got, got2 = self.attach(weapons([3, ammo]))     # an optic (3) on the shield does not go across
            self.assertEqual(got, [ammo])
            self.assertEqual(got2, [ammo])
        got, _ = self.attach(weapons([MAGNUM]))
        self.assertEqual(bots.attach_mods(got), bots.ATTACH_DAMAGE[MAGNUM])      # Magnum's damage
        got, _ = self.attach(weapons([AP]))
        self.assertEqual(bots.attach_penetration(got), bots.ATTACH_PENETRATION[AP])

    def test_only_under_a_shield(self):
        self.settings["shield_pistol_ammo"] = True
        w = weapons([MAGNUM])
        w[0] = [(1, 0, 0), 1, [(MAGNUM, 0, 0)] + [None] * 4]       # an AK-12 in slot 0, a stray handgun in 12
        self.assertEqual(self.attach(w)[0], [])

    def test_the_shield_s_own_record_is_unchanged(self):
        self.settings["shield_pistol_ammo"] = True
        self.assertEqual(self.attach(weapons([3, MAGNUM]), gun=SHIELD)[0], [3, MAGNUM])

    def test_secondary_mode_takes_the_secondary_s_ammo(self):
        self.settings["shield_pistol_ammo"] = "secondary"
        w = weapons([MAGNUM], secondary=[(DEAGLE, 2003, 5), 1, [(EMP, 0, 0), (57, 0, 0), None, None, None]])
        self.assertEqual(self.attach(w)[0], [EMP])                      # the pistol mag (57) stays on the Deagle
        self.assertEqual(self.attach(w, gun=DEAGLE)[0], [57, EMP])      # the Deagle itself as before

    def test_own_deagle_handgun_is_slot_12_s(self):
        # "shield_pistol_own_deagle" names the handgun 185: slot 12's, not the secondary Deagle's parts
        self.settings["shield_pistol_ammo"] = True
        w = weapons([AP], secondary=[(DEAGLE, 2003, 5), 1, [(57, 0, 0)] + [None] * 4], pistol=DEAGLE)
        self.assertEqual(self.attach(w, gun=DEAGLE)[0], [AP])


class RoyaleBots(Base):
    def setUp(self):
        super().setUp()
        saved = dict(bots._STATE.get("bots", {}))
        self.addCleanup(lambda: (bots._STATE["bots"].clear(), bots._STATE["bots"].update(saved)))
        bots._STATE["bots"].clear()

    def test_unset_is_the_old_list(self):
        rng = random.Random(1)
        self.assertTrue(all(lf._brm_bot_gun(rng) in brm.LOOT_GUNS for _ in range(300)))

    def test_the_players_pool(self):
        pool = [242, 194, 198, SHIELD, 1, 9999]
        self.settings["loot_gun_pool"] = pool
        rng = random.Random(2)
        got = {lf._brm_bot_gun(rng) for _ in range(600)}
        self.assertEqual(got, set(lf._loot_gun_pool()) - {SHIELD})     # the MP and the extras; no shield, no junk
        self.assertIn(242, got)
        self.settings["brm_bots_loot_pool"] = False
        self.assertTrue(all(lf._brm_bot_gun(rng) in brm.LOOT_GUNS for _ in range(200)))

    def test_a_sidearm_goes_into_slot_1(self):
        self.settings["loot_gun_pool"] = [242]                           # the MP, a sidearm
        bots._STATE["bots"][0x7001] = {"arm_at": 0.0, "hp": 100, "melee_only": True}
        out = lf._brm_arm(10.0)
        b5 = [m for m in out if m[:1] == b"\xb5"][0]
        self.assertEqual(struct.unpack_from("<IBH", b5, 1), (0x7001, 1, 242))
        b = bots._STATE["bots"][0x7001]
        self.assertEqual((b["gun"], b["hold_slot"], b["melee_only"]), (242, 1, False))

    def test_unset_bot_takes_slot_0_from_the_old_list(self):
        # every gun of the old list, its three shotguns (sidearms by item slot) included, goes into slot 0
        for i, gun in enumerate(brm.LOOT_GUNS):
            bots._STATE["bots"][0x7100 + i] = {"arm_at": 0.0, "hp": 100, "melee_only": True}
            with mock.patch.object(lf, "_brm_bot_gun", lambda rng, gun=gun: gun):
                out = lf._brm_arm(10.0)
            b5 = [m for m in out if m[:1] == b"\xb5"][0]
            self.assertEqual(struct.unpack_from("<IBH", b5, 1), (0x7100 + i, 0, gun))


class EmpAmmo(Base):
    TABLE = {"198": 3, "205": 30, "237": 1}

    def cyborg_on(self, on=True):
        p = mock.patch.object(cyborg, "active", lambda: on)
        p.start()
        self.addCleanup(p.stop)

    def test_unset_as_before(self):
        self.cyborg_on()
        self.assertEqual(lf.gun_capacity(EMP_LAUNCHER), (1, 1))
        self.assertEqual(lf.gun_capacity(EMP_MSGL), (6, 6))
        self.assertEqual(lf.gun_capacity(EMP_GRENADE), (1, 1))
        self.assertEqual(lf._cyborg_loot_ammo(EMP_LAUNCHER, bots.GUNS[EMP_LAUNCHER]), (1, 0))

    def test_cyborg_only(self):
        self.settings["cyborg_max_ammo_extra"] = self.TABLE
        self.cyborg_on(False)
        self.assertEqual(lf.gun_capacity(EMP_LAUNCHER), (1, 1))
        self.assertEqual(lf.gun_capacity(EMP_MSGL), (6, 6))

    def test_spares_in_cyborg(self):
        self.settings["cyborg_max_ammo_extra"] = self.TABLE
        self.cyborg_on()
        self.assertEqual(lf.gun_capacity(EMP_LAUNCHER), (1, 4))                # 1 loaded + 3 spare shots
        self.assertEqual(lf.gun_capacity(EMP_MSGL), (6, 36))                   # Gun Game's 6 + 30
        self.assertEqual(lf.gun_capacity(EMP_GRENADE), (2, 2))                 # a throwable: 2 in hand
        self.assertEqual(lf.gun_capacity(EMP_GRENADE, pouch=True), (3, 3))     # with the Gear Pouch
        self.assertEqual(lf.gun_capacity(1), lf._gun_capacity_base(1))         # an AK-12: untouched
        self.assertEqual(lf._cyborg_loot_ammo(EMP_LAUNCHER, bots.GUNS[EMP_LAUNCHER]), (1, 3))
        self.assertEqual(lf._cyborg_loot_ammo(EMP_MSGL, bots.GUNS[EMP_MSGL]), (6, 30))
        self.settings["max_ammo_extra"] = {"205": 10}                          # the old global one adds on top
        self.assertEqual(lf.gun_capacity(EMP_MSGL), (6, 46))

    def test_ammo_box_fills_the_spares(self):
        self.settings["cyborg_max_ammo_extra"] = self.TABLE
        self.cyborg_on()
        st = {1: [EMP_LAUNCHER, 0, 1, 0, 1, 4]}
        with mock.patch.object(lf, "_ammo_state", lambda e: st):
            out = lf.ammo_refill(0x3001, full=True)
        self.assertEqual(struct.unpack_from("<IQHHH", out[0], 1)[2:], (EMP_LAUNCHER, 1, 3))

    def test_picked_up_launcher_keeps_its_spares(self):
        self.settings["cyborg_max_ammo_extra"] = self.TABLE
        self.cyborg_on()
        st = {}
        saved = bots._PLAYERS.get(0x3001)
        bots._PLAYERS[0x3001] = {}
        self.addCleanup(lambda: bots._PLAYERS.pop(0x3001) if saved is None else bots._PLAYERS.update({0x3001: saved}))
        with mock.patch.object(lf, "_ammo_state", lambda e: st), \
                mock.patch.object(bots, "last_pick_slot", lambda e: 1), \
                mock.patch.object(bots, "picked_sidearm", lambda e: (EMP_LAUNCHER, 7, (1, 3))):
            lf.ammo_picked_gun(0x3001)
        self.assertEqual(st[1], [EMP_LAUNCHER, 7, 1, 3, 1, 4])

    def test_a_third_emp_grenade(self):
        self.settings["cyborg_max_ammo_extra"] = self.TABLE
        self.cyborg_on()
        st = {3: [EMP_GRENADE, 0, 2, 0, 2, 2]}
        with mock.patch.object(lf, "_ammo_state", lambda e: st):
            out = lf._loot_nade(0x3001, 5012)
        b5 = [m for m in out if m[:1] == b"\xb5"][0]
        self.assertEqual(struct.unpack_from("<H", b5, len(b5) - 2)[0], 2)     # 1 + the 2 more
        self.assertEqual(st[3][2], 3)
        st = {3: [EMP_GRENADE, 0, 3, 0, 3, 3]}
        with mock.patch.object(lf, "_ammo_state", lambda e: st):
            lf._loot_nade(0x3001, 5012)
        self.assertEqual(st[3][2], 3)                                           # never more than 3
        self.settings["cyborg_max_ammo_extra"] = {}
        st = {3: [EMP_GRENADE, 0, 2, 0, 2, 2]}
        with mock.patch.object(lf, "_ammo_state", lambda e: st):
            lf._loot_nade(0x3001, 5012)
        self.assertEqual(st[3][2], 2)                                           # unset: 2, as before


class EmpLikeRocketBattle(Base):
    def setUp(self):
        super().setUp()
        for target, value in ((cyborg, "active"), (cyborg, "is_cyborg")):
            p = mock.patch.object(target, value, (lambda: True) if value == "active" else (lambda k: k == ("pid", 1)))
            p.start()
            self.addCleanup(p.stop)

    def test_unset_as_before(self):
        self.assertEqual(lf._cyborg_emp_like(("pid", 1), EMP_LAUNCHER, 100.0, 8.0), 8.0)
        self.assertIs(bots._STATE.get("blast_damage_hook"), lf._cyborg_emp_like)

    def test_rocket_battle_s_damage_on_a_cyborg(self):
        self.settings["cyborg_emp_damage_like"] = ROCKET_BATTLE
        for gun in (EMP_LAUNCHER, EMP_MSGL, EMP_GRENADE):
            own = bots.explosive_damage(gun, 100.0)
            self.assertEqual(lf._cyborg_emp_like(("pid", 1), gun, 100.0, own), 200.0)       # within 2 m
            self.assertAlmostEqual(lf._cyborg_emp_like(("pid", 1), gun, 250.0, 1.0), 116.5)  # half way to 3 m
            self.assertEqual(lf._cyborg_emp_like(("pid", 1), gun, 350.0, 1.0), 33.0)         # 3-4 m
        self.assertEqual(lf._cyborg_emp_like(("pid", 1), EMP_LAUNCHER, 600.0, 8.0), 8.0)     # beyond 4 m: its own
        self.assertEqual(lf._cyborg_emp_like(("pid", 1), EMP_GRENADE, 100.0, 8.0, 0.5), 100.0)   # Blast Protection
        self.assertEqual(lf._cyborg_emp_like(("pid", 2), EMP_LAUNCHER, 100.0, 8.0), 8.0)     # a human
        self.assertEqual(lf._cyborg_emp_like(("pid", 1), 220, 100.0, 85.0), 85.0)            # a frag
        self.assertEqual(bots.explosive_damage(ROCKET_BATTLE, 100.0), 200.0)                 # 249 itself unchanged

    def test_not_in_cyborg(self):
        self.settings["cyborg_emp_damage_like"] = ROCKET_BATTLE
        with mock.patch.object(cyborg, "active", lambda: False):
            self.assertEqual(lf._cyborg_emp_like(("pid", 1), EMP_LAUNCHER, 100.0, 8.0), 8.0)

    def test_junk_setting(self):
        for junk in (True, "x", 9999, 1):        # 1 = an AK-12, not a blast
            self.settings["cyborg_emp_damage_like"] = junk
            self.assertEqual(lf._cyborg_emp_like(("pid", 1), EMP_LAUNCHER, 100.0, 8.0), 8.0)

    def test_a_cyborg_bot_in_the_blast(self):
        self.settings["cyborg_emp_damage_like"] = ROCKET_BATTLE
        saved = dict(bots._STATE["bots"])
        self.addCleanup(lambda: (bots._STATE["bots"].clear(), bots._STATE["bots"].update(saved)))
        bots._STATE["bots"].clear()
        bots._STATE["bots"][0x7005] = {"hp": 500.0, "pos": [0.0, 0.0, 0.0], "team": 2}
        hooks = {k: bots._STATE.get(k) for k in ("grenade_player_hook", "drone_blast_hook")}
        for k in hooks:
            bots._STATE[k] = None
        self.addCleanup(lambda: bots._STATE.update(hooks))
        with mock.patch.object(bots, "line_of_sight", lambda *a, **k: True), \
                mock.patch.object(bots, "_stat_key", lambda e: ("pid", 1) if e == 0x7005 else ("bot", e)), \
                mock.patch.object(bots, "current_entity", lambda e: e):
            out = []
            bots._hurt_around(1, (100.0, 0.0, 0.0), {"weapon": EMP_LAUNCHER, "thrower": 0x3001}, out, lambda m: None)
        self.assertEqual(bots._STATE["bots"][0x7005]["hp"], 300.0)               # 500 - 200


if __name__ == "__main__":
    unittest.main()
