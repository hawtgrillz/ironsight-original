# SPDX-License-Identifier: AGPL-3.0-only
"""Spotted / Tagged assist rewards (Dec 18; reward_trigger.lua detect_character 33 +10,
search_character 34 +25): a teammate whose drone marked the victim gets a RewardInfo when
someone else on the team kills it. Match setting "detect_rewards", off by default."""
import os
import struct
import sys
import time
import unittest
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import bots, login_flow as lf, matchstate  # noqa: E402

M, K, V, E = 0x7D001, 0x7D002, 0x7D003, 0x7D004     # marker, killer (M's team), victim, victim's teammate


class DetectRewards(unittest.TestCase):
    def setUp(self):
        saved = {k: bots._STATE.get(k) for k in ("reward_hook", "ffa", "record_hook", "kill_score_hook",
                                                 "death_hooks", "team_point_hook", "assist_hook",
                                                 "assist_reward_hook", "kill_bp_hook", "kill_feed_hook",
                                                 "zone_death_hook", "friendly_fire", "detect_reward_hook")}
        extras = dict(bots.EXTRAS)

        def restore():
            bots._STATE.update(saved)
            bots.EXTRAS.clear()
            bots.EXTRAS.update(extras)
            for e in (M, K, V, E):
                bots._PLAYERS.pop(e, None)
                bots._STATS.pop(bots._stat_key(e), None)
                bots._LAST_PART.pop(e, None)
                bots._DAMAGE.pop(e, None)
                bots._STREAKS.pop(bots._stat_key(e), None)
        self.addCleanup(restore)
        bots.EXTRAS.update(rewards=True, respawn=False)
        for k in ("reward_hook", "record_hook", "kill_score_hook", "team_point_hook", "assist_hook",
                  "assist_reward_hook", "kill_bp_hook", "kill_feed_hook", "zone_death_hook"):
            bots._STATE[k] = None
        bots._STATE.update(ffa=False, friendly_fire=False, death_hooks={}, detect_reward_hook=lf._detect_rewards)
        for e, team in ((M, 0), (K, 0), (V, 1), (E, 1)):
            bots._PLAYERS[e] = {"team": team, "hp": 100.0}
            bots._STATS.pop(bots._stat_key(e), None)
        lf._MARKS.clear()
        lf._MARK_KINDS.clear()
        self.addCleanup(lf._MARKS.clear)
        self.addCleanup(lf._MARK_KINDS.clear)
        self.me = SimpleNamespace(account_id=7, entity=M, launch_id=b"M" * 16)
        self.foe = SimpleNamespace(account_id=9, entity=E, launch_id=b"E" * 16)
        self.killer = SimpleNamespace(account_id=8, entity=K, launch_id=b"K" * 16)
        self.settings = {}
        self.pushed, self.logged = [], []
        for p in (mock.patch.dict(matchstate.MATCH.players, {b"M" * 16: self.me, b"E" * 16: self.foe,
                                                             b"K" * 16: self.killer}, clear=True),
                  mock.patch.object(lf, "_player_of", lambda s: self.who),
                  mock.patch.object(lf.drones, "controller_of", lambda d: self.who.entity),
                  mock.patch.object(lf, "_broadcast", lambda msgs: None),
                  mock.patch.object(lf, "match_settings", lambda: dict(self.settings)),
                  mock.patch.object(lf, "_push_tcp", lambda p, msgs: self.pushed.append((p.entity, list(msgs)))),
                  mock.patch.object(lf, "_drone_points_after", lambda e: []),
                  mock.patch.object(lf, "_log_event", lambda ev, **kw: self.logged.append((ev, kw))),
                  mock.patch.object(bots, "point_rate", lambda: 1.0)):
            p.start()
            self.addCleanup(p.stop)
        self.who = self.me

    def mark(self, who, enemy, kind=3, ms=1000):
        self.who = who
        lf.detect_enemy(None, b"\x9a" + struct.pack("<IBII", enemy, kind, ms, 0x5555))

    def score(self, e):
        return (bots._STATS.get(bots._stat_key(e)) or {}).get("score", 0)

    def cds(self, entity):
        out = []
        for e, msgs in self.pushed:
            for m in msgs:
                if e == entity and m[:1] == b"\xcd":
                    out.append(struct.unpack_from("<IHHI", m, 1))
        return out

    def test_off_by_default(self):
        self.mark(self.me, V)
        bots.kill_msgs(V, K, 1)
        self.assertEqual(self.pushed, [])
        self.assertEqual(self.score(M), 0)
        self.assertEqual(self.logged, [])

    def test_a_uav_sighting_gives_spotted(self):
        self.settings["detect_rewards"] = True
        self.mark(self.me, V, kind=3)
        bots.kill_msgs(V, K, 1)
        self.assertEqual(self.cds(M), [(12, 33, 0, 10)])
        self.assertEqual(self.score(M), 10)
        self.assertEqual([kw["reason"] for ev, kw in self.logged if ev == "detect_reward"], [33])

    def test_an_observer_tag_gives_tagged(self):
        self.settings["detect_rewards"] = True
        self.mark(self.me, V, kind=3)
        self.mark(self.me, V, kind=lf.OBSERVER_MARK, ms=20000)     # both live: one popup, the tag's
        bots.kill_msgs(V, K, 1)
        self.assertEqual(self.cds(M), [(30, 34, 0, 25)])
        self.assertEqual(self.score(M), 25)

    def test_not_the_killer_nor_the_other_team_nor_a_faded_mark(self):
        self.settings["detect_rewards"] = True
        self.mark(self.killer, V)                   # the killer's own mark: the kill's reward is enough
        self.mark(self.foe, V)                      # the victim's teammate can't mark them
        bots.kill_msgs(V, K, 1)
        self.assertEqual(self.pushed, [])
        self.mark(self.me, V)
        for kinds in lf._MARK_KINDS[V].values():
            for k in kinds:
                kinds[k] = time.monotonic() - 0.1   # faded
        bots.kill_msgs(V, K, 1)
        self.assertEqual(self.pushed, [])
        self.assertEqual(self.score(M), 0)

    def test_log_only(self):
        self.settings["detect_rewards"] = "log"
        self.mark(self.me, V)
        bots.kill_msgs(V, K, 1)
        self.assertEqual(self.pushed, [])
        self.assertEqual(self.score(M), 0)
        (ev, kw), = [x for x in self.logged if x[0] == "detect_reward"]     # (q1219b) the mark's own detect_mark too
        self.assertEqual((ev, kw["reason"], kw["points"], kw["given"]), ("detect_reward", 33, 10, False))

    def test_none_in_free_for_all_or_for_a_team_kill(self):
        self.settings["detect_rewards"] = True
        self.mark(self.me, V)
        bots._STATE["ffa"] = True
        bots.kill_msgs(V, K, 1)
        self.assertEqual(self.pushed, [])
        bots._STATE.update(ffa=False, friendly_fire=True)
        self.mark(self.me, K)
        bots.kill_msgs(K, M, 1)                     # M's team kill of K, whom M marked
        self.assertEqual(self.pushed, [])

    def test_the_marker_scoreboard_row_goes_with_the_kill(self):
        self.settings["detect_rewards"] = True
        bots._PIDS[M] = 0x51
        self.addCleanup(bots._PIDS.pop, M, None)
        self.mark(self.me, V)
        msgs = bots.kill_msgs(V, K, 1)
        rows = [m for m in msgs if m[:1] == b"\xad" and struct.unpack_from("<I", m, 1)[0] == 0x51]
        self.assertEqual(len(rows), 1)
        self.assertEqual(struct.unpack_from("<H", rows[0], 6)[0], 10)     # u32 id, u8, u16 score


if __name__ == "__main__":
    unittest.main()
