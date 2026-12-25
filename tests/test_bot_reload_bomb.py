# SPDX-License-Identifier: AGPL-3.0-only
"""Nov 5, a player: watching a bot after death, no reload and no bomb animation to see. A bot's reload now shows as a player's does
(ChangeSubAction f3 01, then its new ammo in a 9c and f3 48), and a bot
planting or defusing holds the bomb (slot 6, f3 46 / 47) and its fire."""
from pathlib import Path
import struct
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import bots  # noqa: E402

ENT = 0x2101


def rifle():
    for gun, g in sorted(bots.GUNS.items()):
        if bots.gun_kind(gun) == "rifle" and int(g.get("mag") or 0) == 30 and int(g.get("max_ammo") or 0) >= 90:
            return int(gun), int(g["max_ammo"])
    raise unittest.SkipTest("no 30-round rifle in GUNS")


def subs(msgs, ent=ENT):
    return [(m[5], m[6]) for m in msgs if m[:1] == b"\xf3" and struct.unpack_from("<I", m, 1)[0] == ent]


class Base(unittest.TestCase):
    def setUp(self):
        self.gun, self.max_ammo = rifle()
        self.saved = (dict(bots.EXTRAS), bots._STATE.get("ammo_hook"), bots._STATE.get("bots"))
        bots.EXTRAS.update(trigger=True, ammo=True)
        gun, total = self.gun, self.max_ammo

        def hook(entity, slot):
            return b"\x9c" + struct.pack("<IQHHH", entity, 77, gun, 30, total - 30)
        bots._STATE["ammo_hook"] = hook
        self.bot = {"hp": 100, "team": 0, "gun": self.gun, "pos": [0, 0, 0], "block": None}
        bots._STATE["bots"] = {ENT: self.bot}

    def tearDown(self):
        bots.EXTRAS.clear()
        bots.EXTRAS.update(self.saved[0])
        bots._STATE["ammo_hook"] = self.saved[1]
        bots._STATE["bots"] = self.saved[2] if self.saved[2] is not None else {}


class Reload(Base):
    def test_a_dry_magazine_reloads_with_the_animation_and_the_new_ammo(self):
        out = []
        got = bots._bot_reload(ENT, self.bot, 30, 100.0, out)
        self.assertEqual(got, 30)
        self.assertEqual(subs(out), [(bots.SUB_RELOAD_DRY, 0)])
        self.assertEqual(self.bot["reserve"], self.max_ammo - 60)       # one magazine from the reserve
        self.bot["mag"] = got
        # the trigger released meanwhile: no idle stance in the middle of the reload
        self.bot.update(trigger=True, release_at=100.0)
        out = []
        bots._trigger_tick(ENT, self.bot, 100.1, out)
        bots._trigger_tick(ENT, self.bot, 100.7, out)
        self.assertNotIn((bots.SUB_IDLE, 0), subs(out))
        bots._reload_tick(ENT, self.bot, 101.0, out)
        self.assertNotIn(b"\x9c", [m[:1] for m in out])                 # not done yet
        out = []
        bots._reload_tick(ENT, self.bot, 100.0 + bots.RELOAD_ANIM_SECONDS, out)
        nine_c = [m for m in out if m[:1] == b"\x9c"]
        self.assertEqual(len(nine_c), 1)
        self.assertEqual(struct.unpack_from("<IQHHH", nine_c[0], 1),
                         (ENT, 77, self.gun, 30, self.max_ammo - 60))
        self.assertEqual(subs(out), [(bots.SUB_IDLE, 0)])
        self.assertIsNone(self.bot.get("reload_done"))

    def test_an_empty_reserve_still_gives_a_magazine(self):
        self.bot["reserve"] = 0
        self.assertEqual(bots._bot_reload(ENT, self.bot, 30, 5.0, []), 30)
        self.assertEqual(self.bot["reserve"], 0)
        self.bot["reserve"] = 12
        self.assertEqual(bots._bot_reload(ENT, self.bot, 30, 5.0, []), 12)

    def test_no_9c_for_another_gun(self):
        bots._STATE["ammo_hook"] = lambda e, s: b"\x9c" + struct.pack("<IQHHH", e, 1, self.gun + 1, 7, 21)
        self.assertIsNone(bots._bot_ammo_msg(ENT, self.bot))

    def test_extras_off_sends_nothing(self):
        bots.EXTRAS.update(trigger=False, ammo=False)
        out = []
        bots._bot_reload(ENT, self.bot, 30, 1.0, out)
        bots._reload_tick(ENT, self.bot, 10.0, out)
        self.assertEqual(out, [])


class BombInHand(Base):
    def test_plant_shows_the_bomb_and_gives_the_gun_back(self):
        out = bots.bomb_in_hand(ENT)
        self.assertEqual(out[0], b"\x9c" + struct.pack("<IQHHH", ENT, 0, 248, 0, 1))
        self.assertEqual(out[1], b"\x85" + struct.pack("<IBIB", ENT, 6, 0x414, 0))
        self.assertEqual(subs(out), [(0x12, 0), (0x13, 0), (0x14, 0), (bots.SUB_PLANT, 0)])
        self.assertTrue(self.bot["acting"])
        back = bots.bomb_out_of_hand(ENT)
        self.assertEqual(back[0][:1], b"\x9c")
        self.assertEqual(struct.unpack_from("<H", back[0], 13)[0], self.gun)
        self.assertEqual(back[1], b"\x85" + struct.pack("<IBIB", ENT, 0, 0x414, 0))
        # (Dec 17, bot_switch_draw) the draw starts; 13 / 14 / the idle follow at a player's times (_switch_tick)
        self.assertEqual(subs(back), [(0x12, 0)])
        self.assertEqual([c for _t, c in self.bot["switch_subs"]], [0x13, 0x14, bots.SUB_IDLE])
        self.assertEqual(bots.bomb_out_of_hand(ENT), [])                 # only once

    def test_defuse_kit(self):
        out = bots.bomb_in_hand(ENT, defuse=True)
        self.assertEqual(out[0], b"\x9c" + struct.pack("<IQHHH", ENT, 0, 248, 1, 0))
        self.assertEqual(subs(out)[-1], (bots.SUB_DEFUSE, 0))

    def test_sidearm_on_an_empty_magazine_in_a_fight(self):
        """Nov 21, a player: a fighting bot whose magazine runs dry draws its
        pistol ("bots_secondary_on_empty"), and goes back to its primary,
        reloaded, once no enemy has been in sight for a while."""
        pistol = next((g for g in sorted(bots.GUNS) if bots.gun_kind(g) == "pistol"), None)
        if pistol is None:
            self.skipTest("no pistol in GUNS")
        saved = {k: bots._STATE.get(k) for k in ("secondary_on_empty", "secondary_hook", "weapon_profile", "bot_gun_hook")}
        self.addCleanup(lambda: bots._STATE.update(saved))
        bots._STATE.update(secondary_on_empty=True, secondary_hook=lambda e: pistol, weapon_profile=None, bot_gun_hook=None)
        wp = bots.bot_profile(self.bot, ENT)
        out = []
        self.bot["target"] = None
        left, mag = bots._empty_mag(ENT, self.bot, wp, 100.0, out)     # no enemy: an ordinary reload
        self.assertNotIn("on_secondary", self.bot)
        self.assertEqual(subs(out), [(bots.SUB_RELOAD_DRY, 0)])
        self.bot.pop("reload_done", None)
        out = []
        self.bot["target"] = 0x401
        left, mag = bots._empty_mag(ENT, self.bot, wp, 101.0, out)
        self.assertEqual(self.bot["gun"], pistol)
        self.assertEqual(self.bot["hold_slot"], 1)
        self.assertEqual(mag, bots.bot_capacity(ENT, pistol)[0] or 12)
        self.assertIn(b"\x85" + struct.pack("<IBIB", ENT, 1, 0x414, 0), out)
        self.assertEqual(bots.bot_weapon(ENT), pistol)
        # still fighting: it keeps the pistol; quiet for SECONDARY_BACK_SECONDS: the rifle again, reloaded
        out = []
        bots._secondary_back(ENT, self.bot, 102.0, out)
        self.assertEqual(out, [])
        self.bot["target"] = None
        bots._secondary_back(ENT, self.bot, 102.0 + bots.SECONDARY_BACK_SECONDS - 0.1, out)
        self.assertEqual(self.bot["gun"], pistol)
        bots._secondary_back(ENT, self.bot, 102.0 + bots.SECONDARY_BACK_SECONDS + 0.1, out)
        self.assertEqual(self.bot["gun"], self.gun)
        self.assertEqual(self.bot["hold_slot"], 0)
        self.assertIn(b"\x85" + struct.pack("<IBIB", ENT, 0, 0x414, 0), out)
        self.assertIn((bots.SUB_RELOAD_DRY, 0), subs(out))
        # off: as before
        bots._STATE["secondary_on_empty"] = False
        self.bot["target"] = 0x401
        self.assertIsNone(bots._to_secondary(ENT, self.bot, 110.0, []))

    def test_sidearm_with_the_gun_game_hook_set_as_live(self):
        """Nov 28, a player's report: login_flow
        always sets bot_gun_hook (it answers only in Gun Game), and its being set kept every bot off its pistol."""
        pistol = next((g for g in sorted(bots.GUNS) if bots.gun_kind(g) == "pistol"), None)
        if pistol is None:
            self.skipTest("no pistol in GUNS")
        saved = {k: bots._STATE.get(k) for k in ("secondary_on_empty", "secondary_hook", "weapon_profile", "bot_gun_hook")}
        self.addCleanup(lambda: bots._STATE.update(saved))
        bots._STATE.update(secondary_on_empty=True, secondary_hook=lambda e: pistol, weapon_profile=None,
                           bot_gun_hook=lambda e: None)
        self.bot["target"] = 0x401
        self.assertIsNotNone(bots._to_secondary(ENT, self.bot, 101.0, []))
        self.assertEqual(self.bot["gun"], pistol)
        for k in ("on_secondary", "primary_gun", "primary_reserve"):
            self.bot.pop(k, None)
        self.bot["gun"] = self.gun
        bots._STATE["bot_gun_hook"] = lambda e: 5            # a Gun Game level gun: no sidearm
        self.assertIsNone(bots._to_secondary(ENT, self.bot, 102.0, []))

    def test_a_shotgun_or_machine_pistol_sidearm_is_drawn_a_launcher_is_not(self):
        """Dec 16, a player: bots knifed or kept reloading. A bot whose sidearm was a shotgun
        (SPAS-12 191) or machine pistol (Glock 18C 213) never drew it ("not_a_pistol"); the M320 (193) still isn't."""
        saved = {k: bots._STATE.get(k) for k in ("secondary_on_empty", "secondary_hook", "weapon_profile", "bot_gun_hook")}
        self.addCleanup(lambda: bots._STATE.update(saved))
        for side, drawn in ((191, True), (213, True), (193, False), (205, False)):
            for k in ("on_secondary", "primary_gun", "primary_reserve"):
                self.bot.pop(k, None)
            self.bot["gun"] = self.gun
            bots._STATE.update(secondary_on_empty=True, secondary_hook=lambda e, g=side: g, weapon_profile=None,
                               bot_gun_hook=None)
            self.bot["target"] = 0x401
            got = bots._to_secondary(ENT, self.bot, 101.0, [])
            self.assertEqual(got is not None, drawn, side)
            self.assertEqual(self.bot["gun"], side if drawn else self.gun)

    def test_secondary_log(self):
        """Nov 22, a player's report: the
        bot_secondary event says why, once per life (every switch)."""
        pistol = next((g for g in sorted(bots.GUNS) if bots.gun_kind(g) == "pistol"), None)
        if pistol is None:
            self.skipTest("no pistol in GUNS")
        keys = ("secondary_on_empty", "secondary_hook", "weapon_profile", "bot_gun_hook", "secondary_log_hook")
        saved = {k: bots._STATE.get(k) for k in keys}
        self.addCleanup(lambda: bots._STATE.update(saved))
        seen = []
        bots._STATE.update(secondary_on_empty=True, secondary_hook=lambda e: 0, weapon_profile=None,
                           bot_gun_hook=None, secondary_log_hook=lambda **kw: seen.append(kw["why"]))
        self.bot["target"] = 0x401
        self.assertIsNone(bots._to_secondary(ENT, self.bot, 100.0, []))
        self.assertIsNone(bots._to_secondary(ENT, self.bot, 101.0, []))
        self.assertEqual(seen, ["no_sidearm"])                  # once this life
        self.bot["dead_until"] = 50.0                           # a new life
        bots._STATE["secondary_hook"] = lambda e: pistol
        self.assertIsNotNone(bots._to_secondary(ENT, self.bot, 102.0, []))
        self.assertEqual(seen, ["no_sidearm", "switched"])

    def test_a_dead_bot_gets_nothing_back(self):
        bots.bomb_in_hand(ENT)
        self.bot["hp"] = 0
        self.assertEqual(bots.bomb_out_of_hand(ENT), [])
        self.assertNotIn("acting", self.bot)

    def test_holds_its_fire_while_acting_and_lets_go_when_not_kept_up(self):
        import time
        bots.bomb_in_hand(ENT)
        now = time.monotonic()
        bots.keep_acting(ENT, now)
        self.assertGreater(self.bot["acting_until"], now)
        # combat_tick: acting -> no target; expired -> the gun back
        sent = []
        saved = (bots.BOTS_SHOOT, bots.is_live, bots._STATE.get("finished"), bots._STATE.get("paused"))
        try:
            bots.BOTS_SHOOT = True
            bots.is_live = lambda: True
            bots._STATE["finished"] = bots._STATE["paused"] = False
            self.bot["target"] = 0x401
            bots.combat_tick(lambda m: None, sent.extend, lambda e: None)
            self.assertIsNone(self.bot["target"])
            self.assertTrue(self.bot.get("acting"))
            self.bot["acting_until"] = 0.0
            bots.combat_tick(lambda m: None, sent.extend, lambda e: None)
            self.assertNotIn("acting", self.bot)
            self.assertIn((0x12, 0), subs(sent))                # the gun's draw (bot_switch_draw: the idle later)
            self.assertEqual(self.bot["switch_subs"][-1][1], bots.SUB_IDLE)
        finally:
            bots.BOTS_SHOOT, bots.is_live = saved[0], saved[1]
            bots._STATE["finished"], bots._STATE["paused"] = saved[2], saved[3]

    def test_an_enemy_in_front_breaks_the_plant(self):
        """Nov 21, a player: a report ("bots_act_break_on_enemy"); off, as before."""
        import time
        from unittest import mock
        saved = (bots.BOTS_SHOOT, bots.is_live, bots._STATE.get("finished"), bots._STATE.get("paused"),
                 bots._STATE.get("act_break_on_enemy"))
        enemy = ("player", 0x401, [500, 0, 0])
        try:
            bots.BOTS_SHOOT = True
            bots.is_live = lambda: True
            bots._STATE["finished"] = bots._STATE["paused"] = False
            for on, drone in ((False, False), (True, True), (True, False)):
                bots._STATE["act_break_on_enemy"] = on
                bots.bomb_in_hand(ENT)
                bots.keep_acting(ENT, time.monotonic())
                seen = ("drone", 7, [1, 0, 0]) if drone else enemy
                with mock.patch.object(bots, "_targets", lambda *a, **k: seen):
                    bots.combat_tick(lambda m: None, [].extend, lambda e: None)
                if on and not drone:
                    self.assertNotIn("acting", self.bot)                 # bomb away: it fights
                    self.assertIn("act_broken_at", self.bot)
                else:
                    self.assertTrue(self.bot.get("acting"))              # a drone, or the setting off: it goes on
                    bots.bomb_out_of_hand(ENT)
        finally:
            bots.BOTS_SHOOT, bots.is_live = saved[0], saved[1]
            bots._STATE["finished"], bots._STATE["paused"] = saved[2], saved[3]
            bots._STATE["act_break_on_enemy"] = saved[4]


if __name__ == "__main__":
    unittest.main()
