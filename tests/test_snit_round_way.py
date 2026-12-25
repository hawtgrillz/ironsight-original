# SPDX-License-Identifier: AGPL-3.0-only
"""Team Sniper the round way (Dec 17, and the end screen
showed only the red/blue overlay). A trial, "snit_round_way" (off by default): a new Team Sniper match opens with
3b 0b + c5 (the game's prepare_round_client: gamemode_snit.lua's start camera) before the countdown, c5 0a after its
3b 0a, and ends as the round modes do (3b 0c, the last round's c6, 3b 0e). Also "bot_drop": the server's own drops
for dead bots, logged."""
from pathlib import Path
import struct
import sys
import time
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from sightline_dev import login_flow, matchstate  # noqa: E402
import test_load_wait as tlw  # noqa: E402  (its round start harness, borrowed: not its tests)

bots = login_flow.bots
TS = 61


def states(out):
    return [m[:3] if m[:1] == b"\xc5" else m[:2] for m in out if m[:1] in (b"\x3b", b"\x94", b"\xc5")]


class Setting(unittest.TestCase):
    def test_off_by_default_and_team_sniper_only(self):
        with mock.patch.object(login_flow, "match_settings", lambda: {}):
            self.assertFalse(login_flow.round_way(TS))
        with mock.patch.object(login_flow, "match_settings", lambda: {"snit_round_way": True}):
            self.assertTrue(login_flow.round_way(TS))
            for mode in (1, 5, 14, 67, 70, 71, None):
                self.assertFalse(login_flow.round_way(mode), mode)

    def score(self, a, b, goal=70):
        with mock.patch.object(login_flow, "_team_scores", lambda mode: {0: a, 1: b}), \
                mock.patch.object(login_flow, "_team_goal", lambda mode: goal):
            m = login_flow.round_way_score(TS)
        self.assertEqual(len(m), 14)
        return struct.unpack("<BII4B", m[1:])

    def test_the_last_rounds_score(self):
        self.assertEqual(self.score(70, 41), (0, 1, 0, 1, 1, 0, 0))     # NAF by kills, no round board (byte 11 = 1)
        self.assertEqual(self.score(52, 60), (1, 0, 1, 4, 1, 0, 0))     # EDEN ahead when the time ran out
        self.assertEqual(self.score(30, 30), (6, 0, 0, 4, 1, 0, 0))     # a draw


@unittest.skipUnless(tlw.REPLAY.exists(), "needs the recorded replay")
class Start(unittest.TestCase):
    LAUNCHES = (b"snit-round-way-a", b"snit-round-way-b")
    ACCOUNTS = (9161, 9162)
    setUp_base = tlw.Base.setUp

    def setUp(self):
        self.setUp_base()
        self.settings.update(load_wait=False, countdown_live_wait=False, snit_round_way=True)
        for s in (self.a, self.b):
            login_flow._match_mode[s.launch_id] = TS
            self.addCleanup(login_flow._live_pending.pop, s.launch_id, None)
            self.addCleanup(login_flow._live_end.pop, s.launch_id, None)

    def test_the_prepare_before_the_countdown_and_its_end_after_live(self):
        with mock.patch.object(login_flow, "_log_event", lambda *a, **k: None):
            out = login_flow.round_start(self.a)
        st = states(out)
        self.assertEqual(st[:4], [b"\x3b\x0b", b"\xc5\x00\x00", b"\x94\x04", b"\x3b\x09"])
        self.assertLess(st.index(b"\x3b\x0a"), st.index(b"\xc5\x0a"))

    def test_with_the_countdown_wait(self):
        self.settings.update(countdown_live_wait=True)
        with mock.patch.object(login_flow, "_log_event", lambda *a, **k: None), \
                mock.patch.object(login_flow, "COUNTDOWN_LIVE_SECONDS", 0.2):
            out = login_flow.round_start(self.a)
            st = states(out)
            self.assertEqual(st[:4], [b"\x3b\x0b", b"\xc5\x00\x00", b"\x94\x04", b"\x3b\x09"])
            self.assertNotIn(b"\x3b\x0a", st)
            time.sleep(0.6)                      # the server's own timer: live whatever the game does
        pushed = states(self.a.pushed)
        self.assertIn(b"\x3b\x0a", pushed)
        self.assertEqual(pushed[pushed.index(b"\x3b\x0a") + 1], b"\xc5\x0a")

    def test_off_and_other_modes_as_before(self):
        self.settings.update(snit_round_way=False)
        st = states(login_flow.round_start(self.a))
        self.assertEqual(st[:2], [b"\x94\x04", b"\x3b\x09"])
        self.assertFalse([m for m in st if m[:1] == b"\xc5" or m == b"\x3b\x0b"])
        self.settings.update(snit_round_way=True)
        login_flow._match_mode[self.b.launch_id] = 1
        login_flow._round_clock.pop(self.a.launch_id, None)
        st = states(login_flow.round_start(self.b))
        self.assertFalse([m for m in st if m[:1] == b"\xc5" or m == b"\x3b\x0b"])


class End(unittest.TestCase):
    LAUNCH = b"snit-round-way-e"

    def setUp(self):
        self.settings = {"snit_round_way": True}
        self.player = matchstate.Player(self.LAUNCH, 9163, "e", matchstate.FIRST_ENTITY + 0x300, 0, None)
        login_flow._match_mode[self.LAUNCH] = TS
        self.addCleanup(login_flow._match_mode.pop, self.LAUNCH, None)
        self.addCleanup(login_flow._finish_due.pop, self.LAUNCH, None)
        login_flow._finished.discard(self.LAUNCH)
        for p in (mock.patch.object(login_flow, "match_settings", lambda: dict(self.settings)),
                  mock.patch.object(login_flow, "_schedule_finish", lambda *a, **k: None),
                  mock.patch.object(login_flow, "_note_rating_teams", lambda p: None),
                  mock.patch.object(login_flow.drones, "end_all", lambda: []),
                  mock.patch.object(login_flow, "_team_scores", lambda mode: {0: 70, 1: 44}),
                  mock.patch.object(login_flow, "_team_goal", lambda mode: 70),
                  mock.patch.object(login_flow, "_log_event", lambda *a, **k: None)):
            p.start()
            self.addCleanup(p.stop)

    def screen(self):
        login_flow._finish_due.pop(self.LAUNCH, None)
        return login_flow._end_of_match(self.player, time.monotonic() - 600)

    def test_the_round_modes_end(self):
        out = self.screen()
        st = [m[:2] for m in out if m[:1] in (b"\x3b", b"\xc6")]
        self.assertEqual(st, [b"\x3b\x0c", b"\xc6\x00", b"\x3b\x0e"])                  # NAF won the round
        self.assertIn(b"\x3e", [m[:1] for m in out])                                   # the final kills score first

    def test_off_as_before(self):
        self.settings["snit_round_way"] = False
        out = self.screen()
        self.assertEqual([m[:2] for m in out if m[:1] in (b"\x3b", b"\xc6")], [b"\x3b\x0e"])


class BotDrop(unittest.TestCase):
    BOT, PLAYER = 0x7F0A1, 0x4F3

    def setUp(self):
        self.events = []
        saved = (bots._STATE.get("bot_drop_hook"), bots._STATE.get("weapon_entry_hook"), bots.DROPS,
                 bots.WEAPON_DROPS, bots._STATE.get("no_weapon_drops"))
        self.addCleanup(lambda: (bots._STATE.__setitem__("bot_drop_hook", saved[0]),
                                 bots._STATE.__setitem__("weapon_entry_hook", saved[1]),
                                 setattr(bots, "DROPS", saved[2]), setattr(bots, "WEAPON_DROPS", saved[3]),
                                 bots._STATE.__setitem__("no_weapon_drops", saved[4])))
        bots.DROPS = bots.WEAPON_DROPS = True
        bots._STATE["no_weapon_drops"] = False
        # login_flow's (no supplies in Cyborg) asks for the match that another test left behind
        self.addCleanup(bots._STATE.__setitem__, "kill_drop_skip_hook", bots._STATE.get("kill_drop_skip_hook"))
        bots._STATE["kill_drop_skip_hook"] = None
        bots._STATE["bot_drop_hook"] = lambda **kw: self.events.append(kw)
        bots._STATE["weapon_entry_hook"] = lambda ent: struct.pack("<HHQB", 112, 0xFFFE, 0, 0)
        bots._STATE["bots"][self.BOT] = {"team": 0, "hp": 0, "pos": [0.0, 0.0, 0.0], "gun": 112, "hold_slot": 0,
                                         "id": b"\x01\x02\x03\x04"}
        self.addCleanup(bots._STATE["bots"].pop, self.BOT, None)

    def test_a_dead_bots_gun_and_supply_are_logged(self):
        self.assertTrue(bots.weapon_drop(self.BOT, pos=[0.0, 0.0, 0.0]))
        self.assertTrue(bots.kill_drop(self.BOT, self.PLAYER, pos=[0.0, 0.0, 0.0]))
        kinds = [(e["drop"], e["gun"]) for e in self.events]
        self.assertEqual(kinds, [("death", 112), ("ammo", bots.DROP_ITEM)])
        self.assertEqual(self.events[0]["bot"], self.BOT)
        self.assertEqual(self.events[0]["held"], 0)

    def test_a_players_drop_isnt_a_bots(self):
        bots._PLAYERS[self.PLAYER] = {"team": 1, "pos": [0.0, 0.0, 0.0]}
        self.addCleanup(bots._PLAYERS.pop, self.PLAYER, None)
        bots.kill_drop(self.PLAYER, self.BOT, pos=[0.0, 0.0, 0.0])
        self.assertEqual(self.events, [])

    def test_the_event_and_its_setting(self):
        logged = []
        with mock.patch.object(login_flow, "_log_event", lambda kind, **kw: logged.append((kind, kw))), \
                mock.patch.object(login_flow, "match_settings", lambda: {}):
            login_flow._bot_drop_event(bot=1, drop="death", gun=220)
        self.assertEqual(logged[0][0], "bot_drop")
        self.assertEqual(logged[0][1]["gun"], 220)
        logged.clear()
        with mock.patch.object(login_flow, "_log_event", lambda kind, **kw: logged.append((kind, kw))), \
                mock.patch.object(login_flow, "match_settings", lambda: {"bot_drop_log": False}):
            login_flow._bot_drop_event(bot=1, drop="death", gun=220)
        self.assertEqual(logged, [])


if __name__ == "__main__":
    unittest.main()
