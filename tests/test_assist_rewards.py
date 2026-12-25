# SPDX-License-Identifier: AGPL-3.0-only
"""Drone destruction assist (42/0: half the drone's points from 20 % of its HP) and the reward for a flash or stun
that still works (31/36 +10 in the assist's place), as in the official recordings (Dec 22). Match settings
"drone_assists" and "debuff_rewards", off by default."""
import os
import struct
import sys
import time
import unittest
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import bots, drones, login_flow as lf  # noqa: E402

H, K, V, O = 0x7E001, 0x7E002, 0x7E003, 0x7E9001     # helper, killer (H's team), victim, the victim's drone
FLASH, STUN, GAS, FRAG = 228, 229, 216, 220


class AssistRewards(unittest.TestCase):
    def setUp(self):
        keys = ("reward_hook", "ffa", "record_hook", "kill_score_hook", "death_hooks", "team_point_hook", "assist_hook",
                "assist_reward_hook", "assist_rate_hook", "kill_bp_hook", "kill_feed_hook", "zone_death_hook",
                "friendly_fire", "detect_reward_hook", "debuff_reward_hook", "bots")
        saved = {k: bots._STATE.get(k) for k in keys}
        extras = dict(bots.EXTRAS)

        def restore():
            bots._STATE.update(saved)
            bots.EXTRAS.clear()
            bots.EXTRAS.update(extras)
            drones._OBJ.pop(O, None)
            drones._DOWN_HELPERS.clear()
            for e in (H, K, V):
                bots._PLAYERS.pop(e, None)
                bots._STATS.pop(("pid", e), None)
                bots._DAMAGE.pop(e, None)
                bots._DEBUFFS.pop(e, None)
                bots._STREAKS.pop(("pid", e), None)
        self.addCleanup(restore)
        bots.EXTRAS.update(rewards=True, respawn=False)
        for k in keys:
            bots._STATE[k] = None
        bots._STATE.update(ffa=False, friendly_fire=False, death_hooks={}, bots={},
                           assist_reward_hook=lf._assist_reward, debuff_reward_hook=lf._debuff_rewards)
        for e, team in ((H, 0), (K, 0), (V, 1)):
            bots._PLAYERS[e] = {"team": team, "hp": 100.0}
            bots._STATS.pop(("pid", e), None)
        self.settings = {}
        self.pushed = []
        who = {e: SimpleNamespace(account_id=e, entity=e, launch_id=b"L" * 16) for e in (H, K)}
        for p in (mock.patch.object(lf, "match_settings", lambda: dict(self.settings)),
                  mock.patch.object(lf, "_kill_player", who.get),
                  mock.patch.object(lf, "_drone_points_after", lambda e: []),
                  mock.patch.object(lf, "_push_tcp", lambda p, msgs: self.pushed.extend((p.entity, m) for m in msgs)),
                  mock.patch.object(lf.progress, "enabled", lambda *a: False),
                  mock.patch.object(bots, "_pid", lambda e: e)):
            p.start()
            self.addCleanup(p.stop)

    def rewards(self, ent):
        return [struct.unpack_from("<IHHI", m, 1)[0::3] for e, m in self.pushed if e == ent and m[:1] == b"\xcd"]

    def stats(self, ent):
        s = bots._STATS.get(bots._stat_key(ent), {})
        return s.get("score", 0), s.get("assists", 0)

    def killed(self, weapon, ago=0.0, also=None):
        for w in (also, weapon):
            if w is not None:
                bots.note_damage(V, H)
                bots.note_debuff(V, H, w)
        for d in (bots._DEBUFFS.get(V, {}), bots._DAMAGE.get(V, {})):
            for a in d:
                d[a] -= ago
        bots.kill_msgs(V, K, 3)

    def test_flash_still_working(self):
        self.settings["debuff_rewards"] = True
        self.killed(FLASH, 1.4)
        self.assertEqual(self.rewards(H), [(31, 10)])
        self.assertEqual(self.stats(H), (10, 0))

    def test_also_with_other_damage(self):
        self.settings["debuff_rewards"] = True
        self.killed(FLASH, 0.5, also=FRAG)
        self.assertEqual(self.rewards(H), [(31, 10)])

    def test_flash_worn_off_is_an_assist(self):
        self.settings["debuff_rewards"] = True
        self.killed(FLASH, 2.0)
        self.assertEqual(self.rewards(H), [(11, 50)])
        self.assertEqual(self.stats(H), (50, 1))

    def test_stun_longer_and_gas_never(self):
        self.settings["debuff_rewards"] = True
        self.killed(STUN, 2.5)
        self.killed(GAS, 0.1)
        self.assertEqual(self.rewards(H), [(31, 10), (11, 50)])

    def test_off_by_default(self):
        self.killed(FLASH, 0.1)
        self.assertEqual(self.rewards(H), [(11, 50)])

    def test_how_long_a_helper_counts(self):
        with mock.patch.dict(bots._STATE):
            for seconds, ago, named in ((5.0, 4.8, 1), (5.0, 6.5, 0), (7.5, 6.5, 1), (7.5, 8.0, 0)):
                bots._STATE["assist_seconds"] = seconds
                bots._DAMAGE[V] = {H: time.monotonic() - ago}
                self.assertEqual(len(bots._assisters(V, K)), named, (seconds, ago))

    def drone(self, lost, kind=15, side=V):
        self.pushed.clear()
        drones._OBJ[O] = {"drone": kind, "called": True, "last12": struct.pack("<6h", *([0] * 6))}
        with mock.patch.object(drones, "side_of", lambda o: side):
            drones.bot_shot(H, O, 3, (0, 0, 100), lambda *a: lost)
            return drones.bot_shot(K, O, 3, (0, 0, 100), lambda *a: 99999.0, lf._drone_down)

    def test_drone_assist_from_a_fifth(self):
        self.settings["drone_assists"] = True
        for kind, pts in ((3, 25), (15, 50), (35, 100)):
            full = drones.DRONES[kind][2]
            out = self.drone(0.2 * full + 0.5, kind)
            self.assertEqual(self.rewards(H), [(42, pts)])
            self.assertEqual(self.rewards(K), [(25, 2 * pts)])
            self.assertIn(H.to_bytes(4, "little"), b"".join(out))
            self.drone(0.185 * full, kind)
            self.assertEqual(self.rewards(H), [])
        self.assertEqual(self.stats(H)[0], 175)

    def test_drone_assist_off_and_other_team(self):
        self.drone(400)
        self.assertEqual(self.rewards(H), [])
        self.settings["drone_assists"] = True
        bots._PLAYERS[H]["team"] = 1
        self.drone(400)
        self.assertEqual(self.rewards(H), [])


if __name__ == "__main__":
    unittest.main()
