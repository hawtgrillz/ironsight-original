# SPDX-License-Identifier: AGPL-3.0-only
"""Bots' shotguns (Dec 17). With match_settings "bot_shotgun_pellets" a bot's landing shotgun shot hits with 1-8 pellets as
the official shots did at that range, each an Attack bf with its own part and range damage (never a mode's flat
damage); its chance to land falls off past the gun's own range; its misses pass outside the spread. Off = as before."""
import os
import random
import sys
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import bots  # noqa: E402
from tests.test_bot_ai import BotCase, make_bot  # noqa: E402

SPAS = 191
VICTIM = 0x4EB             # not one other tests use


class Pellets(unittest.TestCase):
    def test_shotguns_only(self):
        self.assertTrue(bots.is_shotgun(SPAS))
        self.assertTrue(bots.is_shotgun(189))
        self.assertFalse(bots.is_shotgun(1))         # AK-12

    def test_pellet_counts_follow_the_official_shots(self):
        rng = random.Random(7)
        for dist, lo, hi in ((300, 2.7, 3.3), (800, 2.2, 2.8), (1200, 2.0, 2.6), (2000, 1.7, 2.3)):
            n = [bots.pellet_count(dist, rng) for _ in range(20000)]
            self.assertTrue(all(1 <= k <= 8 for k in n))
            self.assertTrue(lo <= sum(n) / len(n) <= hi, (dist, sum(n) / len(n)))

    def test_each_pellet_its_range_damage(self):
        diff = bots._combat_diff(bots.WEAPON_PROFILES["shotgun"])
        wp = dict(bots.WEAPON_PROFILES["shotgun"])            # the mode's profile: damage_set 45
        self.assertEqual(wp.get("damage_set"), 45.0)
        with mock.patch.object(bots, "pellet_count", lambda d, rng=None: 4):
            near = bots.shotgun_hits(diff, 300.0, wp, None, (45.0, 2))
            far = bots.shotgun_hits(diff, 1200.0, wp, None, (45.0, 2))
        self.assertEqual(len(near), 4)
        self.assertEqual(near[0], (bots.gun_damage(SPAS, 2, 300.0), 2))          # 24, not the flat 45
        self.assertTrue(all(d == bots.gun_damage(SPAS, p, 300.0) for d, p in near))
        self.assertTrue(all(d == bots.gun_damage(SPAS, p, 1200.0) for d, p in far))
        self.assertLess(sum(d for d, _ in far), sum(d for d, _ in near))         # it falls off


class InTheFight(BotCase):
    def setUp(self):
        super().setUp()
        for k in ("bot_shotgun_pellets", "kill_hook", "weapon_profile", "sight3d", "hit_line_check"):
            self.addCleanup(bots._STATE.__setitem__, k, bots._STATE.get(k))
        bots._STATE["kill_hook"] = None
        bots._STATE["sight3d"] = None
        bots._STATE["hit_line_check"] = False
        bots._STATE["weapon_profile"] = "rifle"
        timers = list(bots._STATE.get("timers") or [])
        self.addCleanup(lambda: bots._STATE["timers"].__setitem__(slice(None), timers))
        self.addCleanup(bots._DAMAGE.pop, VICTIM, None)
        self.addCleanup(bots._LAST_HIT.pop, VICTIM, None)
        self.addCleanup(bots._PLAYERS.pop, VICTIM, None)
        score = dict(bots._STATE.get("score") or {})
        self.addCleanup(lambda: bots._STATE.__setitem__("score", score))

    def shot(self, dist, on):
        bots._STATE["bot_shotgun_pellets"] = on
        b = make_bot(0x2005, 0, (0, 0, 0), yaw=0)
        b["gun"] = SPAS
        b["next_shot"] = 0
        bots._STATE["bots"] = {0x2005: b}
        bots._PLAYERS[VICTIM] = {"pos": [0, 0, dist], "team": 1, "t": time.monotonic(), "hp": 1000.0}
        with mock.patch.object(random, "random", lambda: 0.0), \
                mock.patch.object(bots, "pellet_count", lambda d, rng=None: 3):
            for _ in range(6):                      # (the bot's reaction time first)
                sent = []
                bots.combat_tick(lambda m: None, sent.extend, lambda e: [])
                attacks = [m for m in sent if m[:1] == b"\xbf"]
                if attacks:
                    break
                b["next_shot"] = 0
                b["reacted_at"] = 0
        return attacks, bots._PLAYERS[VICTIM]["hp"]

    def test_a_landing_shot_hits_with_its_pellets(self):
        attacks, hp = self.shot(400, True)
        self.assertEqual(len(attacks), 3)                       # one Attack bf a pellet, as official
        self.assertLess(hp, 1000.0 - 2 * 8.0)

    def test_off_is_one_hit(self):
        attacks, _hp = self.shot(400, False)
        self.assertEqual(len(attacks), 1)

    def test_the_chance_falls_off_past_the_guns_range(self):
        bots._STATE["bot_shotgun_pellets"] = True
        diff = bots._combat_diff(bots.bot_profile({"gun": SPAS}))
        near = diff["hit"] * bots.range_factor(300.0, 1000.0)
        far = diff["hit"] * bots.range_factor(2000.0, 1000.0)
        self.assertLess(far, near / 2)


if __name__ == "__main__":
    unittest.main()
