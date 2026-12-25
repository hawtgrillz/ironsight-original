# SPDX-License-Identifier: AGPL-3.0-only
"""A player's Resource Takeover requests of Nov 20:

* The first sentinels after 20 seconds: match_settings
  "takeover_first_after_s" (takeover.reset(first_after_s=...)); the first wave's _2 banner keeps its place just
  before the group (the game's own 14 s of 15).
* Sentinels stay near the point they came in at:
  match_settings "takeover_npc_home_m" -> bots._STATE["npc_home_far"]; an NPC's new route ends within that distance
  of where it came in (bots._home_goal).
"""
import os
import random
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import bots  # noqa: E402
from sightline_dev import takeover as tk  # noqa: E402


@unittest.skipUnless(tk.DATA, "no takeover_data.json")
class FirstWave(unittest.TestCase):
    def tearDown(self):
        tk.reset()

    def test_default_15_s(self):
        tk.reset(True, 1024)
        self.assertIsNone(tk.due(114.9, 100.0))
        self.assertEqual(tk.due(115.0, 100.0)["group"], 1)

    def test_20_s_from_the_setting(self):
        tk.reset(True, 1024, first_after_s=20)
        self.assertIsNone(tk.due(115.0, 100.0))
        self.assertIsNone(tk.due(119.9, 100.0))
        self.assertEqual(tk.due(120.0, 100.0)["group"], 1)

    def test_the_banner_comes_just_before_the_group(self):
        tk.reset(True, 1024, first_after_s=20)
        out = tk.first_countdown(100.0, 100.0)
        if not out:
            self.skipTest("no countdown message for this map's groups")
        self.assertEqual(tk.later_msgs(118.9), [])
        later = tk.later_msgs(119.1)
        self.assertEqual(len(later), 1)
        self.assertTrue(later[0][2:2 + later[0][1]].endswith(b"_2"))

    def test_a_bad_setting_keeps_the_default(self):
        tk.reset(True, 1024, first_after_s="soon")
        self.assertEqual(tk.first_after(), tk.FIRST_AFTER_S)


class HomeGoal(unittest.TestCase):
    NODES = [[0.0, 0.0, 0.0], [500.0, 0.0, 0.0], [1400.0, 0.0, 0.0], [3000.0, 0.0, 0.0], [6000.0, 0.0, 0.0],
             [800.0, 900.0, 0.0]]

    def setUp(self):
        self.saved = bots._STATE.get("npc_home_far")
        self.addCleanup(lambda: bots._STATE.__setitem__("npc_home_far", self.saved))

    def test_off_by_default(self):
        bots._STATE["npc_home_far"] = 0.0
        bot = {"npc": "npc_takeover_sentinel", "home": [0.0, 0.0, 0.0]}
        self.assertEqual(bots._home_goal(bot, self.NODES, 4, random.Random(1)), 4)

    def test_a_far_goal_comes_back_near_home(self):
        bots._STATE["npc_home_far"] = 1600.0
        bot = {"npc": "npc_takeover_sentinel", "home": [0.0, 0.0, 0.0]}
        rng = random.Random(3)
        for _ in range(30):
            g = bots._home_goal(bot, self.NODES, 4, rng)
            self.assertIn(g, (0, 1, 2))                 # within 16 m and at about its height (not node 5, 9 m up)
        self.assertEqual(bots._home_goal(bot, self.NODES, 2, rng), 2)    # a near goal stays

    def test_players_bots_are_not_held(self):
        bots._STATE["npc_home_far"] = 1600.0
        bot = {"home": [0.0, 0.0, 0.0]}
        self.assertEqual(bots._home_goal(bot, self.NODES, 4, random.Random(1)), 4)



# A player, Nov 20: a report (match_settings "takeover_reaper_rocket_damage",
# "takeover_hp_rate", "takeover_drop_rate"s)
import struct  # noqa: E402
import time  # noqa: E402

from sightline_dev import login_flow  # noqa: E402
from tests import test_takeover as tt  # noqa: E402
from tests.test_bot_ai import BotCase, make_bot  # noqa: E402


@unittest.skipUnless(tt.REPLAY.exists() and tk.DATA, "needs the recorded replay")
class Rates(unittest.TestCase):
    """In a Takeover match as test_takeover.InTheMatch (its setUp), with the rates set."""
    EXTRA = {"takeover_hp_rate": 0.85, "takeover_drop_rate": 1.3}

    def setUp(self):
        settings = login_flow.match_settings
        self.addCleanup(setattr, login_flow, "match_settings", settings)
        login_flow.match_settings = lambda: dict(settings(), **self.EXTRA)
        tt.InTheMatch.setUp(self)

    def test_health_and_drops(self):
        login_flow.bots._STATE["live_at"] = time.monotonic() - 16.0
        login_flow._takeover_tick()
        npcs = dict(tk.S["alive"])
        bots_ = login_flow.bots._STATE["bots"]
        heavy = next(e for e, n in npcs.items() if n["prop"] == "npc_takeover_heavy")
        self.assertAlmostEqual(bots_[heavy]["hp"], tk.HP["npc_takeover_heavy"] * 0.85)
        # the heavy's 2 trinitium times 1.3 = 2.6: 2 or 3, about 3 in 5 times 3
        tk.S["alive"][heavy]["drop"] = 2
        counts = []
        for _ in range(60):
            tk.S["alive"][heavy] = dict(npcs[heavy], drop=2)
            out = login_flow._takeover_death(heavy, self.pa.entity)
            counts.append(sum(1 for m in out if m[:2] == b"\xb1\x06" and struct.unpack_from("<H", m, 2)[0] == 7007))
        self.assertEqual(set(counts) - {2, 3}, set())
        self.assertGreater(counts.count(3), 15)
        self.assertGreater(counts.count(2), 5)


class ReaperDartDamage(BotCase):
    def setUp(self):
        super().setUp()
        saved = dict(bots._GRENADES)
        self.addCleanup(lambda: (bots._GRENADES.clear(), bots._GRENADES.update(saved)))
        self.addCleanup(bots._STATE.__setitem__, "reaper_rocket_damage_rate",
                        bots._STATE.get("reaper_rocket_damage_rate", 1.0))

    def blast(self, rate):
        bots._STATE["reaper_rocket_damage_rate"] = rate
        reaper = make_bot(0x2301, 3, (0, 0, 0))
        victim = make_bot(0x2302, 1, (0, 0, 1000))
        bots._STATE["bots"] = {0x2301: reaper, 0x2302: victim}
        tcp = []
        with bots._STATE["lock"]:
            obj = bots.bot_launcher_round(0x2301, (0, 0, 0), (0, 0, 1000), 120, bots.REAPER_ROCKET_GUN,
                                          time.monotonic(), tcp, lambda m: None)
        bots.explode_at(obj, (0.0, 120.0, 1000.0), lambda m: None)
        return 100.0 - victim["hp"] if victim["hp"] > 0 else None

    def test_seventy_percent(self):
        full = self.blast(1.0)
        soft = self.blast(0.7)
        self.assertIsNotNone(soft)
        self.assertGreater(full or 100.0, 0)
        self.assertAlmostEqual(soft, min(full if full is not None else 100.0, 100.0) * 0.7, delta=1.0)


@unittest.skipUnless(tt.REPLAY.exists() and tk.DATA, "needs the recorded replay")
class ClockAtTheCountdown(unittest.TestCase):
    """Nov 20, a player's report: match_settings "takeover_live_at_countdown" puts live_at
    (the first wave's clock) at the countdown's end instead of waiting for check_ready / the 30 s fallback."""
    EXTRA = {}

    def setUp(self):
        settings = login_flow.match_settings
        self.addCleanup(setattr, login_flow, "match_settings", settings)
        login_flow.match_settings = lambda: dict(settings(), **self.EXTRA)
        tt.InTheMatch.setUp(self)
        login_flow.bots._STATE["live_at"] = None
        login_flow._round_started.clear()
        self.addCleanup(login_flow.bots._STATE.pop, "live_why", None)

    def start(self):
        t0 = time.monotonic()
        login_flow.round_start(self.a)
        return login_flow.bots._STATE["live_at"] - t0

    def test_off_the_fallback_holds_it(self):
        self.assertAlmostEqual(self.start(), bots.LIVE_FALLBACK_SECONDS, delta=0.5)
        self.assertEqual(login_flow.bots._STATE.get("live_why"), "fallback")

    def test_on_the_countdown_end(self):
        self.EXTRA = {"takeover_live_at_countdown": True}
        self.assertAlmostEqual(self.start(), login_flow.COUNTDOWN_LIVE_SECONDS, delta=0.5)
        self.assertEqual(login_flow.bots._STATE.get("live_why"), "countdown")

    def test_the_first_wave_twenty_seconds_after_it(self):
        self.EXTRA = {"takeover_live_at_countdown": True, "takeover_first_after_s": 20}
        tk.reset(True, 1024, first_after_s=20)
        self.start()
        live = login_flow.bots._STATE["live_at"]
        self.assertIsNone(tk.due(live + 19.9, live))
        self.assertEqual(tk.due(live + 20.0, live)["group"], 1)

    def test_a_player_ready_sooner_still_counts(self):
        self.EXTRA = {"takeover_live_at_countdown": True}
        self.start()
        bots.note_player(self.pa.entity, (0.0, 0.0, 0.0))
        bots.note_player(self.pa.entity, (100.0, 0.0, 0.0))     # moved: ready now
        self.assertLessEqual(login_flow.bots._STATE["live_at"], time.monotonic())
        self.assertEqual(login_flow.bots._STATE.get("live_why"), "ready")


if __name__ == "__main__":
    unittest.main()
