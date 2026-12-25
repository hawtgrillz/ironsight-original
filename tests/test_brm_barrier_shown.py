# SPDX-License-Identifier: AGPL-3.0-only
"""Battle Royale's closing barrier as the game draws it, the bots inside it, and the end for who is dead (Dec 24)."""
import random
import struct
import types
import unittest
from unittest import mock

from sightline_dev import bots, brm
from sightline_dev import login_flow as lf


class Game:
    """The game's circle: the handler of fd (0x1401526b0) and its step each frame (0x140151e70)."""
    def __init__(self):
        self.r = self.named = self.next = self.speed = self.wait = 0.0
        self.moving = self.on = False

    def msg(self, m):
        self.named = float(struct.unpack_from("<I", m, 2)[0])
        if m[1] == 1:
            nxt, speed, wait = struct.unpack_from("<III", m, 6)
            if wait:                                     # with 0 it keeps nothing of the message
                self.r, self.next, self.speed, self.wait, self.on = self.named, float(nxt), speed, wait / 1000.0, True
            self.moving = False

    def frame(self, dt):
        if self.on and not self.moving:
            self.wait -= dt
            self.moving = self.wait <= 0
        if self.moving:
            r = self.r - self.speed * dt
            self.r = max(self.next, r + (self.named - r) * dt)


class Shown(unittest.TestCase):
    def setUp(self):
        saved = dict(brm.S)
        self.addCleanup(lambda: (brm.S.clear(), brm.S.update(saved)))
        brm.reset(True, 1021)
        brm.S.update(start=0.0, plan=brm.plan(1021, centre=[0.0, 0.0, 0.0], rng=random.Random(3)), tick_at=1.0, sent=0)

    def worst(self, game, t, until, sync=True):
        far = 0.0
        while t < until:
            for m in brm.due_msgs(t):
                if sync or m[1] == 1:
                    game.msg(m)
            game.frame(1 / 60.0)
            t += 1 / 60.0
            far = max(far, abs(game.r - brm.circle(t)[1]))
        return far

    def test_the_games_circle_follows_the_servers(self):
        end = brm.S["plan"][-1]["end_at"] + 2.0
        self.assertLess(self.worst(Game(), 0.0, end), 500.0)

    def test_without_the_radius_in_between_it_stood_still(self):
        first = brm.S["plan"][0]
        game = Game()
        self.worst(game, 0.0, first["end_at"] - 0.1, sync=False)
        self.assertGreater(game.r, first["r0"] - 500.0)          # it came in by one second of its speed

    def test_who_joins_while_it_closes_sees_it(self):
        st = brm.S["plan"][0]
        t = (st["close_at"] + st["end_at"]) / 2
        game = Game()
        game.msg(brm.current_msg(t))
        self.assertTrue(game.on)
        brm.S["sent"] = 1
        self.assertLess(self.worst(game, t, st["end_at"]), 500.0)

    def test_no_message_while_it_waits(self):
        self.assertEqual([m[1] for m in brm.due_msgs(0.0)], [1])
        self.assertEqual(brm.due_msgs(5.0), [])

    def test_the_bots_circle_is_the_next_one_before_it_closes(self):
        st = brm.S["plan"][0]
        self.assertAlmostEqual(brm.keep_in(1.0)[2], st["r0"] * 0.9)
        self.assertAlmostEqual(brm.keep_in(st["close_at"] - 5.0)[2], st["r1"] * 0.9)


class Inside(unittest.TestCase):
    NODES = [[float(x), 0.0, 0.0] for x in range(0, 10000, 1000)]

    def goal(self, at, goal, **bot):
        with mock.patch.dict(bots._STATE, {"goal_keep_in": (0.0, 0.0, 3500.0), "keep_memo": None}):
            return bots._kept_in(dict(bot, pos=[float(at), 0.0, 0.0]), goal, self.NODES, random.Random(1))

    def test_goals_outside_are_swapped(self):
        self.assertIsNone(self.goal(0, 3))
        self.assertIn(self.goal(0, 8), (0, 1, 2, 3))
        self.assertEqual(self.goal(9000, 2), 3)                  # outside itself: the nearest point inside
        self.assertIsNone(self.goal(0, 8, npc="x"))

    def test_nothing_without_a_barrier(self):
        with mock.patch.dict(bots._STATE, {"goal_keep_in": None}):
            self.assertIsNone(bots._kept_in({"pos": [0.0, 0.0, 0.0]}, 8, self.NODES, random))


class SeekStuck(unittest.TestCase):
    def test_six_seconds_in_one_place(self):
        b = {"seek_gun": 7, "pos": [0.0, 0.0, 0.0]}
        self.assertFalse(lf._brm_seek_stuck(b, 0.0))
        self.assertFalse(lf._brm_seek_stuck(b, 5.0))
        self.assertTrue(lf._brm_seek_stuck(b, 6.5))
        b["pos"] = [200.0, 0.0, 0.0]
        self.assertFalse(lf._brm_seek_stuck(b, 7.0))
        b["seek_gun"] = 8
        self.assertFalse(lf._brm_seek_stuck(b, 20.0))


class DeadAtTheEnd(unittest.TestCase):
    def end(self, settings):
        me = types.SimpleNamespace(launch_id=b"barrier test", entity=77, account_id=5)
        with mock.patch.dict(bots._PLAYERS, {77: {"dead": True, "hp": 0.0}}), \
                mock.patch.object(lf, "match_settings", lambda: settings), \
                mock.patch.dict(lf._match_mode, {me.launch_id: lf.BR_MODE}), \
                mock.patch.dict(lf._finish_due, clear=True), mock.patch.object(lf, "_finished", set()), \
                mock.patch.object(brm, "active", lambda: True), mock.patch.object(lf, "_schedule_finish"), \
                mock.patch.object(lf, "_note_rating_teams"), mock.patch.object(lf, "_broadcast"), \
                mock.patch.object(lf, "_ffa_end_score", lambda p: []), \
                mock.patch.object(lf, "_respawn_player", return_value=[b"\x8d"]) as back:
            return lf._end_of_match(me, 0.0), back.called

    def test_stays_dead_and_gets_the_end_at_once(self):
        self.assertEqual(self.end({}), ([b"\x3b\x0e"], False))

    def test_as_before_with_the_setting(self):
        self.assertEqual(self.end({"brm_end_respawn": True}), ([b"\x8d"], True))


class WhoWon(unittest.TestCase):
    """Only the last one standing reads Victory (setting "brm_end_result")."""

    def finish(self, settings, aid, winner=("pid", 2)):
        me = mock.Mock(account_id=aid, entity=900 + aid, launch_id=f"who{aid}", slot=aid - 1)
        with mock.patch.object(lf, "match_settings", lambda: settings), mock.patch.dict(lf._match_mode, {me.launch_id: lf.BR_MODE}), \
                mock.patch.dict(lf._finish_due, {me.launch_id: (0.0, "finish")}), mock.patch.object(lf, "_finished", set()), \
                mock.patch.object(brm, "active", lambda: True), mock.patch.dict(brm.S, {"winner": winner}), \
                mock.patch.object(lf, "_brm_alive", lambda: [(("pid", 2), 1, 100.0), (("pid", 1), 0, 50.0)]), mock.patch.object(lf, "_award_later") as award, \
                mock.patch.object(lf, "_log_podium"), mock.patch.object(lf, "results_after_finish"), mock.patch.object(lf, "team_byte", lambda p: p.slot), \
                mock.patch.object(lf, "_finish_gap_seconds", lambda: 0.0), mock.patch.object(lf.matchstate.MATCH, "others", lambda i: []):
            return lf._end_of_match(me, 0.0)[-1].hex(), award.call_args[0][1]

    def test_the_winner_and_the_rest(self):
        on = {"brm_end_result": True}
        self.assertEqual(self.finish(on, 2), ("5100000000000000000202000000" + "00", True))
        self.assertEqual(self.finish(on, 1), ("5100000000000000000002000000" + "01", False))

    def test_the_clock_ran_out(self):
        on = {"brm_end_result": True}
        self.assertEqual((self.finish(on, 2, None)[1], self.finish(on, 1, None)[1]), (True, False))

    def test_as_before_without_it(self):
        self.assertEqual(self.finish({}, 1)[0], "5100000000000000000202000000" + "00")


if __name__ == "__main__":
    unittest.main()
