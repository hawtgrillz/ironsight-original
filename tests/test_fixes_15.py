# SPDX-License-Identifier: AGPL-3.0-only
"""Dec 17 overnight, the original game 100%: Team Battle Royale's barrier and box drops
("tbr_royale", "tbr_drone_drops"), the mode's contribution_point_rate on kill and assist points ("mode_point_rate"),
the bomb going off ("snd_demolition_reward"), and Search and Destroy Hardcore's knock-down (knock_down_modes)."""
import os
import random
import struct
import sys
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import bots, brm, login_flow as lf, snd  # noqa: E402
from tests.test_bot_ai import BotCase, make_bot  # noqa: E402

KILLER, HELPER, VICTIM = 0x2101, 0x2102, 0x2103
DRONE_ITEMS = {i for i, _w in lf.TBR_DROPS if i}


class Plan(unittest.TestCase):
    def test_team_battle_royale_waits_15_s(self):
        p = brm.plan(None, centre=[0, 0, 0], rng=random.Random(1), wait_s=lf.TBR_WAIT_S)
        self.assertEqual(len(p), brm.STEPS)
        for st in p:
            self.assertAlmostEqual(st["close_at"] - st["at"], 15.0)
        self.assertEqual(p[0]["r0"], brm.DEFAULT_SIZE)                   # barrier_max_size 11000
        self.assertAlmostEqual(p[0]["r1"], 11000 * 0.6)
        self.assertAlmostEqual(p[1]["r1"], 11000 * 0.6 * 0.5)
        self.assertAlmostEqual(p[4]["damage"], 5.0 * 1.2 ** 4)

    def test_solo_unchanged(self):
        p = brm.plan(None, centre=[0, 0, 0], rng=random.Random(1))
        self.assertAlmostEqual(p[0]["close_at"] - p[0]["at"], brm.WAIT_S)


class Tbr(unittest.TestCase):
    def setUp(self):
        self.settings = {"tbr_royale": True}
        self.sent = []
        saved_brm, saved_snd = dict(brm.S), dict(snd.S)
        saved_bots, saved_live = dict(bots._STATE.get("bots", {})), bots._STATE.get("live_at")
        nav = dict(bots._NAV)

        def back():
            brm.S.clear(); brm.S.update(saved_brm)
            snd.S.clear(); snd.S.update(saved_snd)
            bots._STATE["bots"] = saved_bots
            bots._STATE["live_at"] = saved_live
            bots._NAV.clear(); bots._NAV.update(nav)
            lf._TBR.clear()
        self.addCleanup(back)
        for name, value in (("match_settings", lambda: self.settings), ("_broadcast", self.sent.extend),
                            ("current_map", lambda: 1001)):
            p = mock.patch.object(lf, name, value)
            p.start()
            self.addCleanup(p.stop)
        brm.reset(False, 1001)
        brm.S["tbr"] = True
        lf._TBR.clear()
        bots._NAV["nodes"] = [[x * 1000.0, 0.0, z * 1000.0] for x in range(-5, 6) for z in range(-5, 6)]
        bots._STATE["bots"] = {}
        bots._STATE["live_at"] = time.monotonic() - 1.0
        snd.S["phase"] = "live"
        snd.S["t0"] = 100.0

    def test_on_only_for_49_with_the_setting(self):
        self.assertTrue(lf._tbr_on(49))
        self.assertFalse(lf._tbr_on(45))
        self.settings["tbr_royale"] = False
        self.assertFalse(lf._tbr_on(49))

    def test_each_round_gets_the_barrier(self):
        lf._tbr_tick()
        fd = [m for m in self.sent if m[:2] == b"\xfd\x01"]
        self.assertEqual(len(fd), 1)                                   # the first step, at the round's live start
        r0, r1, speed, wait_ms = struct.unpack_from("<IIII", fd[0], 2)
        self.assertEqual((r0, r1, speed), (15000, 9000, 450))   # (Dec 18) the level's own barrier size
        self.assertGreater(wait_ms, 14000)
        first_start = brm.S["start"]
        self.sent.clear()
        lf._tbr_tick()
        self.assertEqual([m for m in self.sent if m[:2] == b"\xfd\x01"], [])   # nothing new yet
        snd.S["phase"] = "ended"                                        # between rounds
        lf._tbr_tick()
        self.assertIsNone(brm.S["start"])
        snd.S["phase"], snd.S["t0"] = "live", 200.0                     # the next round
        lf._tbr_tick()
        self.assertIsNotNone(brm.S["start"])
        self.assertGreaterEqual(brm.S["start"], first_start)
        self.assertEqual(len([m for m in self.sent if m[:2] == b"\xfd\x01"]), 1)

    def test_outside_hurts(self):
        lf._tbr_tick()
        brm.S["plan"][0]["c0"] = [0.0, 0.0, 0.0]
        bots._STATE["bots"] = {0x7001: {"hp": 100.0, "pos": [20000.0, 0.0, 0.0], "team": 1},
                               0x7002: {"hp": 100.0, "pos": [10.0, 0.0, 10.0], "team": 0}}
        brm.S["tick_at"] = 0.0
        with mock.patch.object(bots, "_kill_bot", lambda *a, **k: None):
            lf._tbr_tick()
        self.assertEqual(bots._STATE["bots"][0x7001]["hp"], 95.0)        # 5 a second outside
        self.assertEqual(bots._STATE["bots"][0x7002]["hp"], 100.0)

    def test_drops(self):
        self.settings["tbr_drone_drops"] = True
        with mock.patch.object(lf, "_tbr_drop_item", lambda rng: 5536):
            lf._tbr_tick()
        drops = [m for m in self.sent if m[:2] == b"\xb1\x06"]
        self.assertEqual(len(drops), 2)                                 # one per box
        self.assertTrue(all(struct.unpack_from("<H", m, 2)[0] == 5536 for m in drops))

    def test_no_drops_unless_set(self):
        lf._tbr_tick()
        self.assertEqual([m for m in self.sent if m[:2] == b"\xb1\x06"], [])

    def test_the_drop_table(self):
        rng = random.Random(3)
        got = [lf._tbr_drop_item(rng) for _ in range(2000)]
        self.assertTrue(set(got) <= DRONE_ITEMS | {0})
        self.assertGreater(got.count(0), 0)                             # 5 in 100: an empty box
        self.assertEqual(sum(w for _i, w in lf.TBR_DROPS), 100)

    def test_box_spots(self):
        with mock.patch.object(lf, "current_map", lambda: 1017):       # Airport: mission 29's sz_box_a / _b
            spots = lf._tbr_drop_spots([], random.Random(1))
        self.assertEqual(spots, [[-2002.5, 233.0, -295.7], [1901.0, 233.0, 1125.1]])
        spots = lf._tbr_drop_spots(bots._NAV["nodes"], random.Random(1))   # no spots known: two far apart
        self.assertEqual(len(spots), 2)
        self.assertGreater(abs(spots[0][0] - spots[1][0]) + abs(spots[0][2] - spots[1][2]), 5000)

    def test_off_nothing(self):
        brm.S["tbr"] = False
        lf._tbr_tick()
        self.assertEqual(self.sent, [])


class PointRate(BotCase):
    def setUp(self):
        super().setUp()
        bots._STATE["bots"] = {KILLER: make_bot(KILLER, 1, (0, 0, 0)), HELPER: make_bot(HELPER, 1, (0, 0, 100)),
                               VICTIM: make_bot(VICTIM, 0, (0, 0, 900))}
        for e, b in bots._STATE["bots"].items():
            b["id"] = struct.pack("<I", e + 0x100)
        self.pr_saved = (dict(bots._STATS), bots._STATE.get("point_rate_on"), bots._STATE.get("mode_point_rate"),
                         bots._STATE.get("reward_hook"))
        self.rewards = []
        bots._STATE["reward_hook"] = lambda k, kind, w, pts: self.rewards.append(pts)

    def tearDown(self):
        stats, on, rate, hook = self.pr_saved
        bots._STATS.clear(); bots._STATS.update(stats)
        bots._STATE["point_rate_on"], bots._STATE["mode_point_rate"], bots._STATE["reward_hook"] = on, rate, hook
        super().tearDown()

    def kill(self):
        for e in (KILLER, HELPER):
            bots._STATS.pop(bots._stat_key(e), None)
        bots._STREAKS.clear()
        bots.note_damage(VICTIM, HELPER)
        bots.kill_msgs(VICTIM, KILLER, 1)
        return bots._STATS[bots._stat_key(KILLER)]["score"], bots._STATS[bots._stat_key(HELPER)]["score"]

    def test_search_and_destroy_doubles(self):
        bots.apply_rules({"contribution_point_rate": 2})
        bots._STATE["point_rate_on"] = True
        self.assertEqual(bots.point_rate(), 2.0)
        self.assertEqual(self.kill(), (200, 100))
        if self.rewards:
            self.assertEqual(self.rewards[-1], 200)

    def test_off_or_no_rate_as_before(self):
        bots.apply_rules({"contribution_point_rate": 2})
        bots._STATE["point_rate_on"] = False
        self.assertEqual(self.kill(), (100, 50))
        bots._STATE["point_rate_on"] = True
        for rule in ({}, {"contribution_point_rate": 0}, {"contribution_point_rate": "x"}):
            bots.apply_rules(rule)
            self.assertEqual(bots.point_rate(), 1.0, rule)

    def test_the_rules_carry_the_rate(self):
        self.assertEqual(lf.mode_rule(5).get("contribution_point_rate"), 2)
        self.assertEqual(lf.mode_rule(60).get("contribution_point_rate"), 2)
        self.assertEqual(lf.mode_rule(49).get("contribution_point_rate"), 2)
        self.assertIsNone(lf.mode_rule(1).get("contribution_point_rate"))      # TDM: x1


class Demolition(unittest.TestCase):
    def setUp(self):
        self.saved = (dict(bots._PIDS), dict(bots._PLAYERS), dict(bots._STATS), bots._STATE.get("capture_reward_hook"))
        self.got = []
        bots._PIDS[0x3001] = 77
        bots._PLAYERS[0x3001] = {"team": 1}
        bots._STATE["capture_reward_hook"] = lambda e, m: self.got.append((e, m))

    def tearDown(self):
        pids, players, stats, hook = self.saved
        for d, s in ((bots._PIDS, pids), (bots._PLAYERS, players), (bots._STATS, stats)):
            d.clear(); d.update(s)
        bots._STATE["capture_reward_hook"] = hook

    def test_the_planter_gets_200_when_it_goes_off(self):
        with mock.patch.object(snd, "_setting", lambda k, d=None: True if k == "snd_demolition_reward" else d):
            out = snd._demolition_points(77)
        self.assertEqual(len(self.got), 1)
        e, m = self.got[0]
        self.assertEqual(e, 0x3001)
        self.assertEqual(struct.unpack_from("<IHHI", m, 1), (27, 42, 0, 200))
        self.assertEqual(bots._STATS[bots._stat_key(0x3001)]["score"], 200)
        self.assertTrue(out)

    def test_off_or_no_planter(self):
        self.assertEqual(snd._demolition_points(77), [])                 # off by default
        with mock.patch.object(snd, "_setting", lambda k, d=None: True):
            self.assertEqual(snd._demolition_points(None), [])
            self.assertEqual(snd._demolition_points(999), [])           # a bot or someone gone
        self.assertEqual(self.got, [])


class HardcoreKnock(unittest.TestCase):
    """Search and Destroy Hardcore (60, gamemode_sndh.lua): enable_revive, groggy_no_damage_time 700, revive 30 %,
    revive_count 99, team kills on. The knock-down code covers it once 60 is in knock_down_modes."""

    def test_the_scripts_numbers(self):
        self.assertEqual(lf.KNOCK_SAFE_BY_MODE.get(60), 0.7)
        self.assertEqual(lf.KNOCK_REVIVE_CM, 250.0)
        self.assertEqual(lf.KNOCK_REVIVE_S, 3.0)
        self.assertEqual(lf.KNOCK_REVIVED_RATE, 0.30)
        with mock.patch.object(lf, "_knock_match_mode", lambda: 60):
            self.assertEqual(lf._knock_safe_s(), 0.7)
        with mock.patch.object(lf, "_knock_match_mode", lambda: 49):
            self.assertEqual(lf._knock_safe_s(), 0.5)

    def test_a_hardcore_bot_goes_down_not_dead(self):
        saved = dict(bots._STATE.get("bots", {}))
        self.addCleanup(lambda: bots._STATE.__setitem__("bots", saved))
        bots._STATE["bots"] = {0x7001: {"hp": 0.0, "pos": [0, 0, 0], "team": 1},
                               0x7002: {"hp": 100.0, "pos": [500, 0, 0], "team": 1}}
        with mock.patch.object(lf, "match_settings", lambda: {"knock_down_modes": [60]}), \
                mock.patch.object(lf, "_knock_match_mode", lambda: 60):
            msgs = lf._bot_knock_hook(0x7001, 0x7003, 1)
        self.assertTrue(msgs)
        b = bots._STATE["bots"][0x7001]
        self.assertEqual(b["hp"], lf.KNOCK_HP)
        self.assertAlmostEqual(b["protected_until"] - b["knocked"]["t"], 0.7, places=3)
        with mock.patch.object(lf, "match_settings", lambda: {"knock_down_modes": [49, 54]}), \
                mock.patch.object(lf, "_knock_match_mode", lambda: 60):
            bots._STATE["bots"][0x7001] = {"hp": 0.0, "pos": [0, 0, 0], "team": 1}
            self.assertIsNone(lf._bot_knock_hook(0x7001, 0x7003, 1))  # the test server today: 60 not in the list


if __name__ == "__main__":
    unittest.main()
