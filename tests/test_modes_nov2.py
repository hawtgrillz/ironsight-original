# SPDX-License-Identifier: AGPL-3.0-only
"""Nov 2 (the owner): the modes the
server ran as a stand-in now run as themselves, built on the engine of the
mode their script is a copy of (gamemode_info.xml base_game_mode)."""
import os
import struct
import sys
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import login_flow as lf  # noqa: E402
try:  # the round thread off while this module drives SND by hand
    from quiet_pumps import setUpModule, tearDownModule  # noqa: E402,F401
except ImportError:
    from tests.quiet_pumps import setUpModule, tearDownModule  # noqa: E402,F401

bots = lf.bots


class Settings(unittest.TestCase):
    def setUp(self):
        self.settings = {}
        saved = lf.match_settings
        lf.match_settings = lambda: dict(self.settings)
        self.addCleanup(setattr, lf, "match_settings", saved)


class RuleVariants(Settings):
    """57 TDM Rank, 58 Secure Point Rank, 60 SND Hardcore, 68 Pistol CTF."""

    def test_they_run_as_themselves(self):
        for mode in (57, 58, 60, 68):
            self.assertNotIn(mode, lf.STAND_IN_MODES)
            self.assertEqual(lf.custom_room_mode({"c": mode}), mode)
            self.assertEqual(lf.pick_quick_mode([mode]), mode)

    def test_on_the_engine_of_their_base_mode(self):
        self.assertIn(57, lf.TEST_MODES)
        self.assertNotIn(57, lf.NO_DRONE_MODES)         # gamemode_tdm.lua: drones on
        self.assertIn(58, lf.SCP_MODES)
        self.assertIn(60, lf.SND_MODES)
        self.assertIn(68, lf.CTF_MODES)
        for mode in (60, 68):
            self.assertIn(mode, lf.NO_DRONE_MODES)      # enable_drone_system = "false"
        self.assertEqual(lf.BOT_WEAPON_PROFILE[68], "pistol")

    def test_their_own_scores(self):
        self.assertEqual(lf.score_limit(57), 70)
        self.assertEqual(lf.score_limit(58), 3)
        self.assertEqual(lf.score_limit(60), 5)
        self.assertEqual(lf.score_limit(68), 5)

    def test_round_modes_respawn_with_the_round_flag(self):
        for mode in (58, 60):
            self.assertEqual(lf.bd_flag(mode), 1)
        self.assertEqual(lf.bd_flag(57), 0)
        self.assertEqual(lf.bd_flag(68), 0)

    def test_ranked_modes_are_five_a_side(self):
        for mode in (57, 58, 60):
            self.assertEqual(lf.team_cap(mode), 5)
        self.assertEqual(lf.team_cap(1), 6)
        self.assertEqual(lf.team_cap(68), 6)
        self.settings["team_cap"] = 4
        self.assertEqual(lf.team_cap(57), 4)            # the setting still caps it

    def test_pistol_ctf_forces_a_pistol(self):
        d = {"weapons": [[(5, 0xFFFF, 1), 1, [None] * 5]] + [None] * 12}
        out = lf._force_mode_weapon(d, 68)
        self.assertIn(out["weapons"][0][0][0], lf.PISTOLS)

    def test_pistol_ctf_maps_have_flags(self):
        for m in lf.mode_rule(68)["maps"]:
            if m in set(lf.PVP_MAPS.values()):
                self.assertTrue(lf.ctf.has_map(m), m)


class Hardcore(Settings):
    """60: no health regeneration, team kills on (gamemode_sndh.lua)."""

    A, B = 0x9A1, 0x9A2

    def setUp(self):
        super().setUp()
        saved = dict(bots._STATE)
        self.addCleanup(lambda: (bots._STATE.clear(), bots._STATE.update(saved)))
        for e in (self.A, self.B):
            bots._PLAYERS[e] = {"hp": 50.0, "team": 1}
            self.addCleanup(bots._PLAYERS.pop, e, None)

    def test_no_regen(self):
        bots.apply_rules(lf.mode_rule(60))
        self.assertTrue(bots._STATE["no_regen"])
        bots._STATE["finished"] = False
        bots._STATE["regen_at"] = 0.0
        bots._LAST_HIT[self.A] = 0.0
        self.assertEqual(bots.regen_tick(now=time.monotonic() + 100), [])
        bots.apply_rules(lf.mode_rule(5))
        self.assertFalse(bots._STATE["no_regen"])

    def test_team_kill_only_with_friendly_fire(self):
        bots._STATE["ffa"] = False
        bots._STATE["friendly_fire"] = False
        self.assertFalse(bots.is_teamkill(self.A, self.B))
        bots._STATE["friendly_fire"] = True
        self.assertTrue(bots.is_teamkill(self.A, self.B))
        bots._PLAYERS[self.B]["team"] = 0
        self.assertFalse(bots.is_teamkill(self.A, self.B))

    def test_a_team_kill_is_no_kill(self):
        bots._STATE["ffa"] = False
        bots._STATE["friendly_fire"] = True
        before = dict(bots._STATS.get(bots._stat_key(self.B), {"kills": 0}))
        bots.kill_msgs(self.A, self.B, 5)
        after = bots._STATS.get(bots._stat_key(self.B), {"kills": 0})
        self.assertEqual(after.get("kills", 0), before.get("kills", 0))

    def test_team_kill_feed_names_killer_no_assist(self):
        """Nov 3 (a player): a team kill showed no killer in the feed, and the
        team killer got +50 as the victim's helper."""
        bots._STATE["ffa"] = False
        bots._STATE["friendly_fire"] = True
        bots.set_player_id(self.A, 101)
        bots.set_player_id(self.B, 102)
        self.addCleanup(lambda: (bots._PIDS.pop(self.A, None), bots._PIDS.pop(self.B, None)))
        bots._DAMAGE[self.A] = {self.B: time.monotonic()}       # B hurt A, then killed A
        before = bots._STATS.get(bots._stat_key(self.B), {}).get("assists", 0)
        msgs = bots.kill_msgs(self.A, self.B, 5)
        ae = [m for m in msgs if m[:1] == b"\xae"]
        self.assertEqual(len(ae), 1)
        killer, victim = struct.unpack_from("<II", ae[0], 2)
        self.assertEqual((killer, victim), (self.B, self.A))
        self.assertEqual(struct.unpack_from("<H", ae[0], 12)[0], 0)          # no team point
        n = ae[0][33]
        self.assertEqual(n, 0)                                                # no assists listed
        self.assertEqual(bots._STATS.get(bots._stat_key(self.B), {}).get("assists", 0), before)

    def test_friendly_hits_count_as_hits(self):
        class P:
            def __init__(self, ent):
                self.entity, self.team, self.launch_id = ent, 1, bytes([ent & 0xFF]) * 16
        me, other = P(self.A), P(self.B)
        saved = dict(lf.matchstate.MATCH.players)
        self.addCleanup(lambda: (lf.matchstate.MATCH.players.clear(), lf.matchstate.MATCH.players.update(saved)))
        lf.matchstate.MATCH.players.clear()
        lf.matchstate.MATCH.players[me.launch_id] = me
        lf.matchstate.MATCH.players[other.launch_id] = other
        bots._STATE["finished"] = False
        bots._STATE["ffa"] = False
        hit = b"\x90" + struct.pack("<II", self.B, self.A) + bytes(60)
        bots._STATE["friendly_fire"] = False
        self.assertEqual(lf._hit_outcome(me, hit), "friendly")
        bots._STATE["friendly_fire"] = True
        self.assertNotEqual(lf._hit_outcome(me, hit), "friendly")


def block(primary=(5, 0xFFFF, 1), secondary=(180, 31553, 2)):
    w = [None] * 13
    w[0] = [primary, 1, [None] * 5]
    w[1] = [secondary, 0, []]
    w[4] = [(197, 0xFFFF, 0), 0, []]
    tail = bytes(33) + bytes([3]) + b"abc" + b"\x00\x01"
    return {"weapons": w, "tail": tail}


def role_of(d):
    n = d["tail"][33]
    return d["tail"][34:34 + n], d["tail"][34 + n]


class WeaponVariants(Settings):
    """65 Crossbow Battle, 62 Rocketman, 69 Snowball, 56 GunDeathMatch,
    66 Pistol Match Random."""

    def test_they_run_as_themselves(self):
        self.settings["gungame"] = True
        for mode in (65, 62, 69, 56):
            self.assertNotIn(mode, lf.STAND_IN_MODES.keys() - {56})
            self.assertEqual(lf.custom_room_mode({"c": mode}), mode)
            self.assertEqual(lf.pick_quick_mode([mode]), mode)

    def test_drones(self):
        for mode in (65, 69, 56):
            self.assertIn(mode, lf.NO_DRONE_MODES)
        self.assertNotIn(62, lf.NO_DRONE_MODES)            # Rocketman keeps its Blade
        self.assertIn(69, lf.FFA_MODES)
        self.assertNotIn(56, lf.FFA_MODES)

    def test_crossbow_role(self):
        d = lf._force_mode_weapon(block(), 65)
        self.assertIsNone(d["weapons"][0])
        self.assertEqual(d["weapons"][1][0], (194, 0xFFFF, 0))
        self.assertIsNone(d["weapons"][4])                 # no melee
        self.assertEqual(role_of(d), (b"crossbow_player", 1))

    def test_own_crossbow_kept(self):
        d = lf._force_mode_weapon(block(secondary=(194, 20042, 77)), 65)
        self.assertEqual(d["weapons"][1][0], (194, 20042, 77))

    def test_rocketman_role(self):
        d = lf._force_mode_weapon(block(), 62)
        self.assertEqual(d["weapons"][1][0], (249, 0xFFFF, 0))
        self.assertEqual(d["weapons"][3][0], (229, 0xFFFF, 0))
        self.assertEqual(role_of(d), (b"rocket_man_player", 1))

    def test_snowball_role(self):
        d = lf._force_mode_weapon(block(), 69)
        self.assertEqual(d["weapons"][2][0], (252, 0xFFFF, 0))
        self.assertIsNone(d["weapons"][0])
        self.assertEqual(role_of(d), (b"ctb_player", 2))
        self.assertTrue(lf.mode_rule(69).get("player_health_regeneration") == 0)

    def test_bots_fight_with_the_mode_gun(self):
        for mode, gun in ((65, 194), (62, 249), (69, 252)):
            prof = lf.BOT_WEAPON_PROFILE[mode]
            self.assertEqual(bots.WEAPON_PROFILES[prof]["weapon"], gun)

    def test_crossbow_bolts_are_unlimited(self):
        saved = bots._STATE.get("unlimited_ammo")
        self.addCleanup(bots._STATE.__setitem__, "unlimited_ammo", saved)
        bots._STATE["unlimited_ammo"] = True
        self.assertFalse(lf._ammo_tracking())
        bots._STATE["unlimited_ammo"] = False
        self.assertTrue(lf._ammo_tracking())
        self.assertEqual(lf.UNLIMITED_AMMO_MODES, (65,))

    def test_crossbow_bolts_can_run_out(self):
        # Dec 22: "crossbow_unlimited": false. The game fills its spare bolts after each reload; ours go back at once
        self.assertTrue(lf._ammo_unlimited(65))
        self.assertFalse(lf._ammo_unlimited(62))
        self.settings["crossbow_unlimited"] = False
        self.assertFalse(lf._ammo_unlimited(65))
        ent, pushed, a = 0x4B7, [], [194, 7, 0, 2, 1, 5]
        with mock.patch.dict(bots._STATE, {"unlimited_ammo": False, "ammo_recount": True}), \
                mock.patch.object(lf, "_ammo_state", lambda e: {1: a}), \
                mock.patch.object(lf, "_push_tcp", lambda p, msgs: pushed.extend(msgs)):
            for left in (1, 0):
                lf.ammo_client_sync(ent, b"\x9c\x01\x01" + struct.pack("<IH", ent, 194), object())
                self.assertEqual(pushed.pop(), b"\x9c" + struct.pack("<IQHHH", ent, 7, 194, 1, left))
                a[2] = 0
            lf.ammo_client_sync(ent, b"\x9c\x01\x01" + struct.pack("<IH", ent, 194), object())
            self.assertEqual(a[2:4], [0, 0])                                  # nothing left to load
            bots._STATE["ammo_recount"] = False
            pushed.clear()
            lf.ammo_client_sync(ent, b"\x9c\x01\x01" + struct.pack("<IH", ent, 194), object())
            self.assertEqual(pushed, [])

    def test_pistol_random_draws_a_pistol_mode(self):
        seen = {lf.pick_quick_mode([66]) for _ in range(60)}
        self.assertTrue(seen <= {64, 67, 68})
        self.assertGreater(len(seen), 1)
        self.assertIn(lf.custom_room_mode({"c": 66}), (64, 67, 68))


class GunDeathMatch(Settings):
    def setUp(self):
        super().setUp()
        self.settings["gungame"] = True
        saved = dict(lf.gungame.S)
        self.addCleanup(lambda: (lf.gungame.S.clear(), lf.gungame.S.update(saved)))
        lf.gungame.start(set_no=0)
        lf.gungame.S["team"] = True

    def test_gungame_scoring_on_two_teams(self):
        self.assertEqual(lf.score_limit(56), lf.gungame.WIN_POINTS)
        self.assertIn(56, lf.GUNGAME_MODES)
        teams = {("pid", 1): 0, ("pid", 2): 1, ("pid", 3): 1}
        lf.gungame.S["points"].update({("pid", 1): 7, ("pid", 2): 2, ("pid", 3): 12})
        self.assertEqual(lf.gungame.team_levels(teams.get), {0: 3, 1: 6})
        msg = lf.gungame.gdm_score_msg({0: 3, 1: 6})
        self.assertEqual(struct.unpack_from("<II", msg, 5), (3, 6))

    def test_the_block_is_the_level_gun(self):
        d = lf.gungame.apply_block(block(), ("pid", 1))
        self.assertEqual(role_of(d)[0], b"gungame_player")


class TeamBattleRoyal(Settings):
    """49: Search and Destroy's rounds without the bomb (snd.py bomb=False)."""

    def setUp(self):
        super().setUp()
        snd = lf.snd
        self.snd = snd
        saved_bots = dict(bots._STATE)
        saved_players = dict(bots._PLAYERS)
        self.addCleanup(lambda: (bots._STATE.clear(), bots._STATE.update(saved_bots),
                                 bots._PLAYERS.clear(), bots._PLAYERS.update(saved_players), snd.reset()))
        bots._STATE["bots"] = {0x2001: {"hp": 100, "team": 0, "block": None},
                               0x2002: {"hp": 100, "team": 1, "block": None}}
        bots._PLAYERS.clear()
        bots._PLAYERS[0x401] = {"hp": 100, "team": 1, "dead": False}
        bots._STATE["live_at"] = 0.0

        class P:
            entity = 0x401
            launch_id = b"x" * 16
        self.players = [P()]

    def tick(self, now):
        return self.snd.tick(self.players, lambda e, pos=None: [], lambda m: None, now)

    def test_a_round_mode_without_the_bomb(self):
        self.assertIn(49, lf.SND_MODES)
        self.assertIn(49, lf.ELIM_MODES)
        self.assertNotIn(49, lf.BOMB_MODES)
        self.assertIn(49, lf.NO_DRONE_MODES)
        self.assertEqual(lf.bd_flag(49), 1)
        self.assertEqual(lf.custom_room_mode({"c": 49}), 49)
        out = self.snd.start_match(self.players, now=0.0, round_ms=360000, win=5, mode=49,
                                   bomb=False, reset_rows=[b"\xc4row"])
        self.assertEqual(out, [b"\xc4row"])              # the TDM reset, no bomb
        self.assertIsNone(self.snd.S["carrier"])

    def test_wiped_out_side_loses_the_round(self):
        self.snd.start_match(self.players, now=0.0, round_ms=360000, win=5, mode=49, bomb=False)
        self.assertEqual(self.tick(1.0), [])
        bots._STATE["bots"][0x2001]["hp"] = 0               # team 0's only one
        out = self.tick(2.0)
        self.assertEqual(out[0], b"\x3b\x0c")
        self.assertEqual(self.snd.S["score"], {0: 0, 1: 1})
        self.assertEqual(out[1][:2], b"\xc6\x01")

    def test_the_clock_goes_to_more_alive_or_a_draw(self):
        self.snd.start_match(self.players, now=0.0, round_ms=10000, win=5, mode=49, bomb=False)
        self.tick(1.0)
        out = self.tick(11.0)
        self.assertEqual(out[1][:2], b"\xc6\x01")       # 2 alive against 1
        self.assertEqual(self.snd.S["score"], {0: 0, 1: 1})
        bots._STATE["bots"][0x2003] = {"hp": 100, "team": 0, "block": None}
        self.snd.start_match(self.players, now=0.0, round_ms=10000, win=5, mode=49, bomb=False)
        self.tick(1.0)
        out = self.tick(11.0)
        self.assertEqual(out[1][:2], b"\xc6\x06")       # 2 against 2: a draw
        self.assertEqual(self.snd.S["score"], {0: 0, 1: 0})

    def test_rdm_role_keeps_guns_and_drops_grenades(self):
        d = block()
        d["weapons"][2] = [(222, 0xFFFF, 1), 0, []]
        d["weapons"][3] = [(228, 0xFFFF, 1), 0, []]
        out = lf._force_mode_weapon(d, 49)
        self.assertEqual(out["weapons"][0][0], (5, 0xFFFF, 1))
        self.assertEqual(out["weapons"][1][0], (180, 31553, 2))
        self.assertIsNone(out["weapons"][2])
        self.assertIsNone(out["weapons"][3])
        self.assertEqual(role_of(out), (b"rdm_player", 0))

    def test_maps(self):
        fits = [m for m in lf.mode_rule(49)["maps"] if lf.map_fits_mode(49, m)]
        self.assertGreaterEqual(len(fits), 8)


if __name__ == "__main__":
    unittest.main()
