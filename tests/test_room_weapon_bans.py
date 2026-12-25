# SPDX-License-Identifier: AGPL-3.0-only
"""Custom room weapon types set Unused, lives and the rest of the Respawn / Character options (Nov 26). The layout is the game's own converter's (0x1400F3900)."""
import os
import struct
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import bots  # noqa: E402
from sightline_dev import login_flow as lf  # noqa: E402
from sightline_dev.testpaths import REPLAY_17 as _REPLAY_17  # noqa: E402

# A player's Free for All room (Nov 25): Max HP 1, Respawn Invincibility 1 s, Secondary set Unused
CUSTOM_FFA = bytes.fromhex("01000000803f00002041000000803f0000803f000001000000e803000000000000ffe8030000f0000000000000000000000000000000000000000000")


def block(bans=0, lives=255, pen=0, hs=0, skill=0):
    b = bytearray(CUSTOM_FFA)
    o = len(b) - lf.ROOM_OPTS_TAIL
    struct.pack_into("<Q", b, o + 27, bans)
    b[o + 22] = lives
    struct.pack_into("<I", b, o + 18, pen)
    b[o + 8], b[o + 9] = hs, skill
    return bytes(b)


class Options(unittest.TestCase):
    def test_read(self):
        o = lf.room_options(block(bans=0x47FE, lives=10, pen=2000, hs=1, skill=1))
        self.assertEqual((o["bans"], o["lives"], o["death_delay_ms"], o["headshot_only"], o["skill_limit"]),
                         (0x47FE, 10, 2000, 1, 1))

    def test_unlimited_and_out_of_range(self):
        self.assertEqual(lf.room_options(block(lives=255))["lives"], 0)
        self.assertEqual(lf.room_options(block(lives=0))["lives"], 0)
        self.assertEqual(lf.room_options(block(lives=31))["lives"], 0)
        self.assertNotIn("death_delay_ms", lf.room_options(block(pen=6000)))
        self.assertNotIn("headshot_only", lf.room_options(block(hs=2)))
        self.assertEqual(lf.room_options(block(bans=0xFFFF0000 | 0x100))["bans"], 0x100)   # unknown bits dropped

    def test_carried_into_the_match_when_on(self):
        room = {"mode": 1, "bans": 0x100}
        on = {"room_times": True, "room_weapon_bans": True}
        with mock.patch.object(lf, "match_settings", lambda: on):
            self.assertEqual(lf._room_times_asked(room), {"bans": 0x100})
            self.assertIsNone(lf._room_times_asked({"mode": 1, "bans": 0}))
        with mock.patch.object(lf, "match_settings", lambda: {"room_times": True}):
            self.assertIsNone(lf._room_times_asked(room))


class Bans(unittest.TestCase):
    def setUp(self):
        had, old = "room_bans" in bots._STATE, bots._STATE.get("room_bans")

        def restore():
            if had:
                bots._STATE["room_bans"] = old
            else:
                bots._STATE.pop("room_bans", None)
        self.addCleanup(restore)

    def gun_of(self, wtype):
        bots.gun_fire(1)            # loaded
        return next(g for g, f in bots._GUN_FIRE.items() if f and f[0] == wtype)

    def test_types(self):
        ar, smg, sr, lmg, pistol, sg = (self.gun_of(t) for t in (0, 1, 2, 3, 4, 5))
        bots._STATE["room_bans"] = 0
        self.assertFalse(any(bots.room_banned(g) for g in (ar, smg, sr, lmg, pistol, sg)))
        bots._STATE["room_bans"] = 0x47FE          # Assault Rifle only
        self.assertFalse(bots.room_banned(ar))
        self.assertTrue(all(bots.room_banned(g) for g in (smg, sr, lmg, pistol, sg)))
        bots._STATE["room_bans"] = lf.ROOM_BAN_SECONDARY
        self.assertTrue(bots.room_banned(pistol) and bots.room_banned(sg))
        self.assertFalse(bots.room_banned(ar))

    def test_no_knife_when_melee_is_unused(self):
        bot = {"pos": [0.0, 0.0, 0.0], "hp": 100}
        with mock.patch.dict(bots._STATE, {"knife": True, "room_bans": bots.ROOM_BAN_MELEE}):
            self.assertFalse(bots._knife_swing(1, bot, "player", 2, (50.0, 0.0, 0.0), 10.0, []))
            self.assertNotIn("melee_on", bot)

    def test_the_bot_class_pool(self):
        ar = self.gun_of(0)
        rows = [{"gun": ar, "n": 5}, {"gun": self.gun_of(2), "n": 5}]
        with mock.patch.object(lf, "_load_json_cached", lambda *a, **k: {"classes": rows}), \
                mock.patch.object(lf, "match_settings", lambda: {"bot_skinned_guns": False}), \
                mock.patch.object(bots, "GUNS", {r["gun"]: {} for r in rows}):
            bots._STATE["room_bans"] = 0
            self.assertEqual(len(lf._class_pool(None)), 2)
            bots._STATE["room_bans"] = 0x47FE
            self.assertEqual([r["gun"] for r in lf._class_pool(None)], [ar])


class Lives(unittest.TestCase):
    """A room's Respawn limit and Respawn delay penalty: login_flow._room_life counts each death per account and
    round; bots.arm_respawn keeps a player down past the limit and later with each death."""

    def setUp(self):
        self.addCleanup(lf._ROOM_DEATHS.clear)
        lf._ROOM_DEATHS.clear()
        self.lines = []
        for target, name, value in ((lf, "_aid_of_entity", lambda e: 77), (lf, "_room_round", lambda: 0),
                                    (lf, "_push_aid", lambda aid, msgs: self.lines.append(aid))):
            pt = mock.patch.object(target, name, value)
            pt.start()
            self.addCleanup(pt.stop)

    def room(self, **vals):
        pt = mock.patch.dict(bots._STATE, {"room_times": vals})
        pt.start()
        self.addCleanup(pt.stop)

    def test_none_without_the_options(self):
        self.room()
        self.assertIsNone(lf._room_life(5))

    def test_the_limit_counts_per_round(self):
        self.room(lives=2)
        self.assertEqual([lf._room_life(5)[0] for _ in range(4)], [True, True, False, False])
        self.assertEqual(self.lines, [77])                  # told once
        with mock.patch.object(lf, "_room_round", lambda: 2):
            self.assertTrue(lf._room_life(5)[0])            # a new round: back again

    def test_the_penalty_grows(self):
        self.room(death_delay_ms=2000)
        self.assertEqual([lf._room_life(5) for _ in range(3)], [(True, 0.0), (True, 2.0), (True, 4.0)])

    def arm(self, life):
        calls = []
        with mock.patch.dict(bots._STATE, {"room_life_hook": lambda e: life, "timers": []}), \
                mock.patch.dict(bots._PLAYERS, {9001: {"dead": True}}, clear=False):
            once = bots.arm_respawn(9001, lambda: calls.append(1))
            once()
            timers = list(bots._STATE["timers"])
        return calls, timers

    def test_out_of_respawns_stays_down(self):
        calls, timers = self.arm((False, 0.0))
        self.assertEqual(calls, [])

    def test_a_penalty_waits(self):
        calls, timers = self.arm((True, 4.0))
        self.assertEqual(calls, [])
        self.assertEqual(len(timers), 1)
        calls, timers = self.arm((True, 0.0))
        self.assertEqual(calls, [1])


class BotLives(unittest.TestCase):
    """Bots are held to the room's Respawn limit and penalty too (counted per bot, no chat line)."""

    def setUp(self):
        self.addCleanup(lf._ROOM_DEATHS.clear)
        lf._ROOM_DEATHS.clear()
        self.lines = []
        for target, name, value in ((lf, "_aid_of_entity", lambda e: None), (lf, "_room_round", lambda: 0),
                                    (lf, "_push_aid", lambda aid, msgs: self.lines.append(aid))):
            pt = mock.patch.object(target, name, value)
            pt.start()
            self.addCleanup(pt.stop)

    def state(self, room, bots_):
        pt = mock.patch.dict(bots._STATE, {"room_times": room, "bots": bots_})
        pt.start()
        self.addCleanup(pt.stop)

    def test_a_bot_counts_and_is_not_told(self):
        self.state({"lives": 1, "death_delay_ms": 1000}, {500: {"team": 0}, 501: {"team": 0}})
        self.assertEqual([lf._room_life(500) for _ in range(3)], [(True, 0.0), (False, 1.0), (False, 2.0)])
        self.assertEqual(lf._room_life(501), (True, 0.0))      # each bot its own count
        self.assertEqual(self.lines, [])

    def test_npcs_and_strangers_are_left_alone(self):
        self.state({"lives": 1}, {600: {"npc": True}})
        self.assertIsNone(lf._room_life(600))
        self.assertIsNone(lf._room_life(601))

    def kill(self, life):
        timers = []
        with mock.patch.dict(bots._STATE, {"room_life_hook": lambda e: life, "timers": timers,
                                           "bots": {700: {"team": 0, "hp": 0}}}), \
                mock.patch.object(bots, "kill_msgs", lambda *a: []), \
                mock.patch.object(bots, "drop_knives_on", lambda *a: None), \
                mock.patch.object(bots, "_add_team_point", lambda t: None), \
                mock.patch.object(bots, "knock_bot", lambda *a: None), \
                mock.patch.object(bots, "RESPAWN", True):
            bots._kill_bot(700, 700, 1, 100.0, [], lambda m: None)
        return [t for t, _fn in timers]

    def test_out_of_respawns_no_timer(self):
        self.assertEqual(self.kill((False, 0.0)), [])

    def test_a_team_out_of_respawns(self):
        class P:
            def __init__(self, ent, team):
                self.entity, self.team = ent, team
        players = {1: P(10, 1), 2: P(11, 0)}
        self.state({"lives": 1}, {500: {"team": 0}, 501: {"team": 1}})
        with mock.patch.object(lf.matchstate.MATCH, "players", players), \
                mock.patch.object(lf, "match_settings", lambda: {"room_lives": True}), \
                mock.patch.object(lf, "_aid_of_entity", lambda e: e + 1000 if e < 100 else None):
            self.assertIsNone(lf.room_team_out())
            for ent in (500, 11):
                lf._room_life(ent)
                self.assertIsNone(lf.room_team_out())           # one life each: still alive
            lf._room_life(500)
            self.assertIsNone(lf.room_team_out())               # the bot is out, its mate isn't
            lf._room_life(11)
            self.assertEqual(lf.room_team_out(), 0)             # NAF: bot and player both out
            with mock.patch.object(lf, "_room_round", lambda: 2):
                self.assertIsNone(lf.room_team_out())           # a new round: everyone back
        with mock.patch.object(lf, "match_settings", lambda: {}):
            self.assertIsNone(lf.room_team_out())

    def test_penalty_later(self):
        self.assertEqual(self.kill((True, 3.0)), [100.0 + bots.BOT_RESPAWN_SECONDS + 3.0])
        self.assertEqual(self.kill(None), [100.0 + bots.BOT_RESPAWN_SECONDS])


class PlayersMainGun(unittest.TestCase):
    """(Dec 23, our own test) the main gun of a kind the room set Unused is left out by the server; the game shuts the rest itself."""

    def block(self, bans, on=True, weapons=None):
        d = {"weapons": weapons or [[(5, 112, 0), 1, [None] * 5], [(181, 2001, 0), 1, [None] * 5], None, None, [(197, 2501, 0), 0, []]] + [None] * 8,
             "tail": bytes(lf.gungame.ROLE_AT) + b"\x00\x00"}
        with mock.patch.dict(bots._STATE, {"room_bans": bans}), mock.patch.object(lf, "match_settings", lambda: {"room_ban_players": on}):
            out = lf._banned_main_gun_out(d)
        return [w and w[0][0] for w in out["weapons"][:5]], out["tail"][lf.gungame.ROLE_AT + 1]

    def test_the_sidearm_is_in_hand_instead(self):
        self.assertEqual(self.block(1), ([None, 181, None, None, 197], 1))

    def test_no_sidearm_either(self):
        self.assertEqual(self.block(1 | 0xF0), ([None, 181, None, None, 197], 4))

    def test_never_empty_hands_and_only_when_banned(self):
        for bans, on in ((1 | 0xF0 | 0x100, True), (2, True), (0, True), (1, False)):
            self.assertEqual(self.block(bans, on), ([5, 181, None, None, 197], 0), (bans, on))

    def test_the_shield_with_its_handgun(self):
        w = [[(209, 2016, 0), 0, []], [(181, 2001, 0), 1, [None] * 5]] + [None] * 10 + [[(210, 2017, 0), 0, []]]
        with mock.patch.dict(bots._STATE, {"room_bans": 0x4000}), mock.patch.object(lf, "match_settings", lambda: {"room_ban_players": True}):
            out = lf._banned_main_gun_out({"weapons": w, "tail": bytes(lf.gungame.ROLE_AT) + b"\x00\x00"})
        self.assertEqual([bool(x) for x in out["weapons"]], [False, True] + [False] * 11)



@unittest.skipUnless(os.path.exists(_REPLAY_17), "needs the recorded replay")
class TheFirstLife(unittest.TestCase):
    """(Dec 23, our own test: ban_room_322) the player's own EnterGame and what the others are told, not only the next lives."""

    def setUp(self):
        self.ms = {"map": 1001, "bots_per_team": 6, "room_ban_players": True}
        for p in (mock.patch.object(lf, "match_settings", lambda: self.ms), mock.patch.object(lf, "REPLAY_PATH", str(_REPLAY_17)),
                  mock.patch.object(lf, "room_value", lambda key, *a: 9 if key == "bans" else None),
                  mock.patch.dict(lf.matchstate.MATCH.players, {}, clear=True)):
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(bots._STATE.__setitem__, "room_bans", 0)
        self.addCleanup(bots._STATE["bots"].clear)

    def hand(self, message, at):
        d, _end = lf.parse_loadout_block(message, at)
        return d["weapons"][0] and d["weapons"][0][0][0], d["tail"][lf.gungame.ROLE_AT + 1 + d["tail"][lf.gungame.ROLE_AT]]

    def opening(self):
        lf.new_match()
        return next(m for m in lf.match_opening(5, mode=1) if m[0] == 0x77)

    def test_the_opening_has_no_banned_gun(self):
        self.assertEqual(self.hand(self.opening(), 23), (None, 1))
        self.ms["room_ban_players"] = False
        self.assertEqual(self.hand(self.opening(), 23), (1, 0))                  # as before

    def test_nor_have_the_others_it(self):
        p = lf.matchstate.Player(b"L" * 16, 5, "a player", 0x4B1, 0, None)
        lf.matchstate.MATCH.players[b"L" * 16] = p
        bots._STATE["room_bans"] = 9
        af = next(m for m in lf.add_player_for(p) if m[0] == 0xAF)
        self.assertEqual(self.hand(af, lf._parse_add_player(af) + 4), (None, 1))


if __name__ == "__main__":
    unittest.main()
