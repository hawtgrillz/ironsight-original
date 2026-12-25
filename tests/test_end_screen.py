# SPDX-License-Identifier: AGPL-3.0-only
"""The end of a match shows the victory or defeat screen before the podium
(Oct 24, the owner: the podium came straight away). Official TDM: game state
3b 0e, then ~0.4 s later 3b 10 and FinishGame 51 (30.rep, 10.rep)."""
import os
import sys
import time
import unittest
from types import SimpleNamespace

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import bots, login_flow as lf  # noqa: E402


class EndScreen(unittest.TestCase):
    def setUp(self):
        self.p = SimpleNamespace(launch_id=b"E" * 16, entity=0x4E1, account_id=11)
        lf._match_mode[self.p.launch_id] = 1
        lf._round_clock[self.p.launch_id] = time.monotonic() - lf.bot_match_ms(1) / 1000 - 1
        lf._finished.discard(self.p.launch_id)
        lf._finish_due.pop(self.p.launch_id, None)
        bots._PLAYERS[self.p.entity] = {"hp": 100.0, "team": 1}
        self.saved = (bots._STATE.get("finished"), dict(bots._STATE.get("score", {})))
        self.pushed = []
        self._push, self._delays = lf._push_tcp, (lf.END_SCREEN_SECONDS, lf.FINISH_AFTER_RESPAWN_SECONDS)
        lf._push_tcp = lambda player, msgs: self.pushed.extend(msgs)

    def tearDown(self):
        lf._push_tcp = self._push
        lf.END_SCREEN_SECONDS, lf.FINISH_AFTER_RESPAWN_SECONDS = self._delays
        for d in (lf._match_mode, lf._round_clock, lf._finish_due):
            d.pop(self.p.launch_id, None)
        lf._finished.discard(self.p.launch_id)
        bots._PLAYERS.pop(self.p.entity, None)
        bots._STATE["finished"], bots._STATE["score"] = self.saved[0], self.saved[1]

    def test_victory_screen_then_podium(self):
        out = lf.periodic_updates(self.p)
        self.assertIn(b"\x3b\x0e", out)
        self.assertFalse([m for m in out if m[:1] == b"\x51"])
        lf._finish_due[self.p.launch_id] = (time.monotonic() - 0.01, "finish")   # 0.4 s later
        out = lf.periodic_updates(self.p)
        self.assertEqual(out[0], b"\x3b\x10")
        self.assertEqual([m[:1] for m in out][-1], b"\x51")
        self.assertIn(self.p.launch_id, lf._finished)

    def test_finish_a_moment_after_3b10(self):
        """Nov 11, a player (no Winner Ceremony bar): finish_gap_ms sends the 51
        that long after the 3b 10, as official (median 129 ms)."""
        if lf._match_mode.get(self.p.launch_id) == lf.DUEL:
            self.skipTest("Duel has its own gap (DUEL_FINISH_AFTER_SECONDS)")
        saved = lf.match_settings
        lf.match_settings = lambda: {"finish_gap_ms": 120}
        lf.END_SCREEN_SECONDS = 0.05             # its timer done within this test
        try:
            lf.periodic_updates(self.p)
            lf._finish_due[self.p.launch_id] = (time.monotonic() - 0.01, "finish")
            out = lf.periodic_updates(self.p)
            self.assertEqual(out, [b"\x3b\x10"])
            self.assertFalse([m for m in self.pushed if m[:1] == b"\x51"])
            time.sleep(0.3)
            self.assertEqual([m[:1] for m in self.pushed if m[:1] == b"\x51"], [b"\x51"])
            self.assertIn(self.p.launch_id, lf._finished)
        finally:
            lf.match_settings = saved

    def test_podium_comes_without_another_movement_packet(self):
        """The game may stop sending movement once the victory screen is up:
        3b 10 and FinishGame then come from the timer."""
        lf.END_SCREEN_SECONDS = 0.05
        out = lf.periodic_updates(self.p)
        self.assertIn(b"\x3b\x0e", out)
        time.sleep(0.4)
        self.assertEqual(self.pushed[0], b"\x3b\x10")
        # the last before the bots' podium idle (f3 48, podium_idle)
        self.assertEqual([m for m in self.pushed if m[:1] != b"\xf3"][-1][:1], b"\x51")
        self.assertEqual(lf.periodic_updates(self.p).count(b"\x3b\x10"), 0)   # once

    def test_dead_player_in_a_team_mode_gets_the_screen_at_once(self):
        """Official TDM: 3b 0e at the kill that reached the limit, to its
        victim too, with no respawn (Oct 27)."""
        bots._PLAYERS[self.p.entity]["dead"] = True
        out = lf.periodic_updates(self.p)
        self.assertIn(b"\x3b\x0e", out)
        self.assertFalse([m for m in out if m[:1] == b"\x8d"])

    def test_dead_player_respawns_before_the_screen_in_free_for_all(self):
        lf.END_SCREEN_SECONDS, lf.FINISH_AFTER_RESPAWN_SECONDS = 0.05, 0.05
        lf._match_mode[self.p.launch_id] = 2
        lf._round_clock[self.p.launch_id] = time.monotonic() - lf.bot_match_ms(2) / 1000 - 1
        bots._PLAYERS[self.p.entity]["dead"] = True
        out = lf.periodic_updates(self.p)
        self.assertNotIn(b"\x3b\x0e", out)          # the respawn first
        time.sleep(0.5)
        self.assertEqual([m for m in self.pushed if m[:2] in (b"\x3b\x0e", b"\x3b\x10")],
                         [b"\x3b\x0e", b"\x3b\x10"])
        # the last before the bots' podium idle (f3 48, podium_idle)
        self.assertEqual([m for m in self.pushed if m[:1] != b"\xf3"][-1][:1], b"\x51")
        self.assertIn(self.p.launch_id, lf._finished)

    def test_the_podium_does_not_wait_for_the_results(self):
        """Oct 29 (a player, Titan): on Europe the clan and rating results
        are requests to the main server, and the podium waited 1-3 s for
        them. Official: 3b 0e, 3b 10, 51, then the results."""
        from unittest import mock
        calls = []

        def slow_award(player, won):
            calls.append(("award", len(self.pushed)))
            time.sleep(0.5)
        with mock.patch.object(lf, "_award_match", slow_award):
            out = lf.periodic_updates(self.p)
            self.assertIn(b"\x3b\x0e", out)
            lf._finish_due[self.p.launch_id] = (time.monotonic() - 0.01, "finish")
            t0 = time.monotonic()
            out = lf.periodic_updates(self.p)
            self.assertLess(time.monotonic() - t0, 0.2)
            self.assertEqual([m[:1] for m in out], [b"\x3b", b"\x51"])     # no clock (d0) in between
            self.assertEqual(calls, [])                                       # not yet
            time.sleep(0.2)
            self.assertEqual(len(calls), 1)


class ScoreLimitEndsItForEveryone(unittest.TestCase):
    """Oct 25 (a player): a TDM was decided (EDEN at
    100) but one player whose game sent no movement never got the end, the
    match stayed "running", and the next player to queue joined it and got
    its podium within a second."""

    def setUp(self):
        from unittest import mock
        now = time.monotonic()
        self.a = SimpleNamespace(launch_id=b"A" * 16, entity=0x4A1, account_id=21)
        self.b = SimpleNamespace(launch_id=b"B" * 16, entity=0x4B1, account_id=22)
        for p in (self.a, self.b):
            lf._match_mode[p.launch_id] = 1
            lf._round_clock[p.launch_id] = now - 60
            lf._finished.discard(p.launch_id)
            lf._finish_due.pop(p.launch_id, None)
            bots._PLAYERS[p.entity] = {"hp": 100.0, "team": 1}
        self.saved = (bots._STATE.get("finished"), dict(bots._STATE.get("score", {})))
        bots._STATE["finished"] = False
        bots._STATE["score"] = {0: 18, 1: lf.score_limit(1)}
        self.pushed = {}
        others = {self.a.launch_id: [self.b], self.b.launch_id: [self.a]}
        p1 = mock.patch.object(lf, "_push_tcp", lambda player, msgs: self.pushed.setdefault(player.launch_id, []).extend(msgs))
        p2 = mock.patch.object(lf.matchstate.MATCH, "others", lambda launch: others.get(launch, []))
        p1.start()
        p2.start()
        self.addCleanup(p1.stop)
        self.addCleanup(p2.stop)

    def tearDown(self):
        for p in (self.a, self.b):
            for d in (lf._match_mode, lf._round_clock, lf._finish_due):
                d.pop(p.launch_id, None)
            lf._finished.discard(p.launch_id)
            bots._PLAYERS.pop(p.entity, None)
        bots._STATE["finished"], bots._STATE["score"] = self.saved[0], self.saved[1]

    def test_the_quiet_player_gets_the_end_too(self):
        self.assertTrue(lf._match_running([self.b], 1))
        out = lf.periodic_updates(self.a)
        self.assertIn(b"\x3b\x0e", out)
        self.assertIn(b"\x3b\x0e", self.pushed.get(self.b.launch_id, []))   # without a packet of B's
        # and whoever queues now gets a new match, not this one
        self.assertFalse(lf._match_running([self.b], 1))
        from unittest import mock
        with mock.patch.dict(lf._MATCH_INFO, {}, clear=True):
            self.assertIsNone(lf._running_mode(b"C" * 16))


class FreeForAllWinner(unittest.TestCase):
    """Oct 29 (a player): winning Gun Game or Free For All showed Defeat, and
    the result screen had placeholders. Official: 51 0 0 02 <winner's id> 00
    to everyone."""

    def test_finish_names_the_winner(self):
        from unittest import mock
        p = SimpleNamespace(launch_id=b"W" * 16, entity=0x4F1, account_id=0x5150, handle="w")
        other = SimpleNamespace(launch_id=b"X" * 16, entity=0x4F2, account_id=0x5151, handle="x")
        stats = {0x5150: {"kills": 12, "score": 1200}, 0x5151: {"kills": 30, "score": 3000},
                 0x7701: {"kills": 30, "score": 2900}}
        with mock.patch.object(lf.matchstate.MATCH, "players", {p.launch_id: p, other.launch_id: other}), \
                mock.patch.object(lf.bots, "stats_for_pid", lambda pid: stats.get(pid, {})), \
                mock.patch.object(lf, "_bot_names", lambda: [(0x7701, "bot")]):
            self.assertEqual(lf._ffa_mvp(2), 0x5151)
            msg = lf.finish_game(2, 0, 0, 0, mvp=lf._ffa_mvp(2))
            self.assertEqual(msg, b"\x51" + bytes(8) + b"\x02" + (0x5151).to_bytes(4, "little") + b"\x00")

    def test_the_highest_score_wins_not_the_most_kills(self):
        """Nov 12 (a player): second on the podium, Victory on screen. The game
        orders the podium by score and official named the highest score."""
        from unittest import mock
        me = SimpleNamespace(launch_id=b"W" * 16, entity=0x4F1, account_id=0x5160, handle="me")
        top = SimpleNamespace(launch_id=b"X" * 16, entity=0x4F2, account_id=0x5161, handle="top")
        stats = {0x5160: {"kills": 14, "score": 2400}, 0x5161: {"kills": 12, "score": 2600},
                 0x7702: {"kills": 9, "score": 1500}}
        with mock.patch.object(lf.matchstate.MATCH, "players", {me.launch_id: me, top.launch_id: top}), \
                mock.patch.object(lf.bots, "stats_for_pid", lambda pid: stats.get(pid, {})), \
                mock.patch.object(lf, "_bot_names", lambda: [(0x7702, "bot")]):
            self.assertEqual(lf._ffa_mvp(2), 0x5161)
            self.assertTrue(lf._won(top, 2))
            self.assertFalse(lf._won(me, 2))
            orig = lf.match_settings
            with mock.patch.object(lf, "match_settings", lambda: dict(orig(), ffa_win_by_kills=True)):
                self.assertEqual(lf._ffa_mvp(2), 0x5160)

    def test_gun_game_winner_is_the_most_points(self):
        from unittest import mock
        with mock.patch.object(lf.gungame, "active", lambda: True), \
                mock.patch.object(lf.gungame, "winner", lambda: ("pid", 0x5152)):
            self.assertEqual(lf._ffa_mvp(lf.GUNGAME), 0x5152)
            self.assertTrue(lf._won(SimpleNamespace(account_id=0x5152), lf.GUNGAME))
            self.assertFalse(lf._won(SimpleNamespace(account_id=0x5153), lf.GUNGAME))
        with mock.patch.object(lf.gungame, "active", lambda: True), \
                mock.patch.object(lf.gungame, "winner", lambda: None), \
                mock.patch.object(lf.gungame, "_leader", lambda: ("ent", 0x2A01)):
            self.assertEqual(lf._ffa_mvp(lf.GUNGAME), 0)


class NewMatchStartsAtZero(unittest.TestCase):
    """Oct 29 (four players): queueing again right after a match, while
    others were still on its results screen, ended the new match at once
    with the old score: their shown 100 went into the joiner's EnterGame
    score (3e) and from there into the end check."""

    def test_a_new_match_forgets_the_shown_scores(self):
        old = b"O" * 16
        lf._SHOWN_SCORE[old] = {0: 72, 1: 100}
        try:
            lf._setup_bots([], 0)                # a new match: bots set up again
            self.assertNotIn(old, lf._SHOWN_SCORE)
            self.assertEqual(bots._STATE["score"], {0: 0, 1: 0})
        finally:
            lf._SHOWN_SCORE.pop(old, None)


class QuietAfterFinish(unittest.TestCase):
    """Oct 24: games on the result screen froze when the fight went on in
    their direction (respawns, kills, a late joiner's AddPlayer)."""

    def test_finished_players_get_no_fight(self):
        from sightline_dev import login_flow as lf
        launch = b"F" * 16
        lf._finished.discard(launch)     # an earlier test's AFK-leave timer may have marked it
        msgs = [b"\xaf\x01", b"\xae\x00\x01", b"\xbd\x01", b"\x93\x01", b"\xb0\x01", b"\x2b\x01", b"\xab\x01"]
        self.assertEqual(lf._match_msgs_for(launch, msgs), msgs)
        lf._finished.add(launch)
        try:
            self.assertEqual(lf._match_msgs_for(launch, msgs), [b"\xb0\x01", b"\x2b\x01", b"\xab\x01"])
        finally:
            lf._finished.discard(launch)

if __name__ == "__main__":
    unittest.main()


class DuelEnd(EndScreen):
    """Nov 4, a player's report. Official Duel:
    3b 0e at the last kill, 3b 10 ~70 ms later, FinishGame ~0.3 s after."""

    def setUp(self):
        super().setUp()
        lf._match_mode[self.p.launch_id] = lf.DUEL
        lf._round_clock[self.p.launch_id] = time.monotonic() - lf.bot_match_ms(lf.DUEL) / 1000 - 1

    def test_victory_screen_then_podium(self):
        out = lf.periodic_updates(self.p)
        self.assertIn(b"\x3b\x0e", out)
        due, stage = lf._finish_due[self.p.launch_id]
        self.assertEqual(stage, "finish")
        self.assertLess(due - time.monotonic(), 0.1)
        time.sleep(0.15)
        self.assertEqual(self.pushed[:1], [b"\x3b\x10"])
        self.assertFalse([m for m in self.pushed if m[:1] == b"\x51"])     # not yet
        time.sleep(0.4)
        # the last before the bots' podium idle (f3 48, podium_idle)
        self.assertEqual([m for m in self.pushed if m[:1] != b"\xf3"][-1][:1], b"\x51")
        self.assertIn(self.p.launch_id, lf._finished)

    def test_podium_comes_without_another_movement_packet(self):
        pass        # covered above (both steps come from timers)

    def test_the_podium_does_not_wait_for_the_results(self):
        pass        # Duel's FinishGame comes from its own timer (above)
