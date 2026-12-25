# SPDX-License-Identifier: AGPL-3.0-only
"""Capture the Flag: the capturer's reward (its banner and sound) in the
official order, and the draw at the end of a match (Oct 29 / Nov 4, a player).

Official bytes:
  capture  RewardInfo cd 43/82 +200 to the capturer (47 of 47 captures the
           recording player made, 26 recordings), score +200
  draw     FinishGame 51 <own> <other> 06 00000000 02 (9 of 9 drawn Capture
           the Flag matches, 5 of 5 drawn Team Deathmatch), 49.rep 2-2
"""
from pathlib import Path
import struct
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import login_flow  # noqa: E402

ctf = login_flow.ctf
bots = login_flow.bots
scp = login_flow.scp

TAKEOVER = bytes.fromhex("cd2b00000052000000c8000000000000000000000000000000000000000000000000000000")
DRAW_2_2 = bytes.fromhex("510200000002000000060000000002")      # replays_official/49.rep


class P:
    def __init__(self, ent):
        self.entity = ent


class CtfCase(unittest.TestCase):
    def setUp(self):
        # the server's background round thread (ctf_pump) resets a CTF match
        # with no players; hold its lock so it can't run mid-test
        login_flow._ctf_lock.acquire()
        self.addCleanup(login_flow._ctf_lock.release)
        bots._PLAYERS.clear()
        bots._STATE["object"] = 1000
        ctf.start_match(1006)
        self.sent = []
        self.hook = bots._STATE.get("capture_reward_hook")
        bots._STATE["capture_reward_hook"] = lambda ent, msg: self.sent.append((ent, msg))

    def tearDown(self):
        bots._STATE["capture_reward_hook"] = self.hook
        ctf.reset()


class Capture(CtfCase):
    def test_capturer_gets_the_flag_takeover_reward(self):
        naf, eden = 0x401, 0x411
        bots._PIDS[naf] = 0x0ABCDE1
        bots._STATS.pop(("pid", 0x0ABCDE1), None)
        self.addCleanup(bots._PIDS.pop, naf, None)
        self.addCleanup(bots._STATS.pop, ("pid", 0x0ABCDE1), None)
        bots._PLAYERS[naf] = {"team": 0, "dead": False, "pos": list(ctf.S["flags"][1]["pos"])}
        bots._PLAYERS[eden] = {"team": 1, "dead": False, "pos": [0, 0, 0]}
        took = ctf.on_pickup(naf, b"\xb3" + struct.pack("<I", ctf.S["flags"][1]["obj"]))
        self.assertEqual(took[1], bots.reward_msg(ctf.REWARD_TAKE, 50))          # the take's own +50
        before = bots._STATS.get(bots._stat_key(naf), {}).get("score", 0)
        goal = ctf._obj("t_goal_naf")["pos"]
        bots._PLAYERS[naf]["pos"] = [goal[0], goal[1] - 50, goal[2]]
        out = ctf.tick([P(naf), P(eden)])
        self.assertEqual(ctf.S["score"], {0: 1, 1: 0})
        self.assertEqual(bots._STATS[bots._stat_key(naf)]["score"], before + ctf.TAKEOVER_POINTS)
        # official order (Oct 31: a capture was silent; Nov 4, a player:
        # still silent, ours sent the +200 before the capture): the flag
        # home, the team score, the capturer's +200 (to them alone), two
        # ContributionPoints, the second with the capture counted, then the
        # goal-in event
        self.assertEqual([m[0] for m in out], [0xB1, 0x3E, 0xCD, 0xAD, 0xAD, 0x98, 0xD2, 0xD2])   # d2s
        self.assertEqual(out[2], TAKEOVER)
        self.assertEqual(out[2].only_for, naf)
        self.assertEqual(struct.unpack_from("<II", out[3], 14), (0, 0))
        self.assertEqual(struct.unpack_from("<II", out[4], 14), (0, 1))
        self.assertEqual(struct.unpack_from("<H", out[3], 6), struct.unpack_from("<H", out[4], 6))
        self.assertIn(b"trigger_goalin_naf_send", out[5])
        self.assertEqual(self.sent, [])          # nothing ahead of the capture itself
        # nothing more on the next tick (the flag is home again)
        self.assertEqual(ctf.tick([P(naf), P(eden)]), [])


class FlagRewards(CtfCase):
    def test_take_return_and_carrier_kill(self):
        naf, eden = 0x401, 0x411
        for ent, pid in ((naf, 0x0ABCDE2), (eden, 0x0ABCDE3)):
            bots._PIDS[ent] = pid
            bots._STATS.pop(("pid", pid), None)
            self.addCleanup(bots._PIDS.pop, ent, None)
            self.addCleanup(bots._STATS.pop, ("pid", pid), None)
        bots._PLAYERS[naf] = {"team": 0, "dead": False, "pos": list(ctf.S["flags"][1]["pos"])}
        bots._PLAYERS[eden] = {"team": 1, "dead": False, "pos": list(ctf.S["flags"][1]["pos"])}
        took = ctf.on_pickup(naf, b"\xb3" + struct.pack("<I", ctf.S["flags"][1]["obj"]))   # take from base
        # official (80 of 84): b5, the +50 to the taker, ContributionPoint, flag_taken
        self.assertEqual([m[0] for m in took], [0xB5, 0xCD, 0xAD, 0x98, 0xAD, 0xB4, 0xD2, 0xD2])   #
        self.assertEqual(took[1], bots.reward_msg(ctf.REWARD_TAKE, 50))
        self.assertEqual(took[1].only_for, naf)
        self.assertIn(b"flag_taken_naf_send", took[3])
        ctf.on_death(naf, eden)                                                   # carrier killed
        self.assertEqual(self.sent, [(eden, bots.reward_msg(ctf.REWARD_CARRIER_KILL, 50))])
        ctf.S.setdefault("dropped_at", {})[1] = 0.0
        back = ctf.on_pickup(eden, b"\xb3" + struct.pack("<I", ctf.S["flags"][1]["obj"]))  # its own flag back
        # official (73 of 78): b5, +50, ContributionPoint, the flag home, the
        # second ContributionPoint (return counted), the recover event
        self.assertEqual([m[0] for m in back],
                         [0xB5, 0xCD, 0xAD, 0xB1, 0xAD, 0x98, 0xAD, 0xB4, 0xD2, 0xD2, 0xD2])          #
        self.assertEqual(back[1], bots.reward_msg(ctf.REWARD_RECOVER, 50))
        self.assertEqual(back[1].only_for, eden)
        self.assertIn(b"trigger_recove_eden_send", back[5])
        self.assertEqual(len(self.sent), 1)

    def test_bots_get_no_popup(self):
        bot = 0x7F0003
        bots._STATE.setdefault("bots", {})[bot] = {"id": 0x0ABCDE4, "team": 0, "pos": list(ctf.S["flags"][1]["pos"])}
        self.addCleanup(bots._STATS.pop, ("pid", 0x0ABCDE4), None)
        self.addCleanup(bots._STATE["bots"].pop, bot, None)
        took = ctf.on_pickup(bot, b"\xb3" + struct.pack("<I", ctf.S["flags"][1]["obj"]))
        self.assertEqual([m[0] for m in took], [0xB5, 0xAD, 0x98, 0xAD, 0xB4, 0xD2, 0xD2])   #


class Delivery(unittest.TestCase):
    """login_flow._broadcast: a ForPlayer message reaches its player alone,
    in its place, with their DronePoint after the batch."""

    class Sess:
        def __init__(self):
            self.got = []

        def push(self, m):
            self.got.append(bytes(m))

    class Pl:
        def __init__(self, ent, launch):
            self.entity, self.launch_id = ent, launch
            self.session = Delivery.Sess()

    def test_only_the_capturer_gets_the_reward(self):
        a, b = self.Pl(0x501, b"L-a"), self.Pl(0x502, b"L-b")
        players = login_flow.matchstate.MATCH.players
        saved = dict(players)
        players.clear()
        players.update({1: a, 2: b})
        dp = login_flow._drone_points_after
        login_flow._drone_points_after = lambda ent: [b"\xc9" + struct.pack("<I", ent)]
        try:
            msgs = [b"\xb1home", b"\x3e" + bytes(24), ctf.ForPlayer(TAKEOVER, a.entity), b"\xadone", b"\x98goal"]
            login_flow._broadcast(msgs)
        finally:
            login_flow._drone_points_after = dp
            players.clear()
            players.update(saved)
        self.assertEqual([m[0] for m in a.session.got], [0xB1, 0x3E, 0xCD, 0xAD, 0x98, 0xC9])
        self.assertEqual(a.session.got[2], TAKEOVER)
        self.assertEqual([m[0] for m in b.session.got], [0xB1, 0x3E, 0xAD, 0x98])
        # and _push_tcp itself never gives one to someone else
        login_flow._push_tcp(b, [ctf.ForPlayer(TAKEOVER, a.entity)])
        self.assertEqual(len(b.session.got), 4)


class Draw(unittest.TestCase):
    def test_draw_has_no_winning_team(self):
        self.assertEqual(login_flow.team_finish(0, {0: 2, 1: 2}), DRAW_2_2)
        self.assertEqual(login_flow.team_finish(1, {0: 2, 1: 2}), DRAW_2_2)

    def test_wins_and_losses_unchanged(self):
        self.assertEqual(struct.unpack("<IIBIB", login_flow.team_finish(0, {0: 5, 1: 1})[1:]), (5, 1, 0, 0, 0))
        self.assertEqual(struct.unpack("<IIBIB", login_flow.team_finish(1, {0: 5, 1: 1})[1:]), (1, 5, 1, 0, 1))

    def test_secure_point_draw(self):
        had, saved = "score" in scp.S, scp.S.get("score")
        try:
            scp.S["score"] = {0: 1, 1: 1}
            self.assertEqual(scp.finish_game_msg(0)[9:], b"\x06" + bytes(4) + b"\x02")
        finally:
            if had:
                scp.S["score"] = saved
            else:
                scp.S.pop("score", None)


if __name__ == "__main__":
    unittest.main()
