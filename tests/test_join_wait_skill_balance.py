# SPDX-License-Identifier: AGPL-3.0-only
"""Dec 17, a player. (1) A requeue right after a match lengthened their countdown to
30 s also where they went into a match under way, while everyone from the lobby went in after 5 s
("requeue_join_same"). (2) The two top players kept landing on the same team: on a tie the team pick now looks at the
players' recent kills per
death and at who is still on the way in ("team_balance_skill", off by default)."""
from pathlib import Path
import struct
import sys
import time
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from ironsight_retail.protocol import Frame  # noqa: E402
from sightline_dev import login_flow, matchstate  # noqa: E402
import test_requeue_wait as trw  # noqa: E402  (its Quick Match harness, borrowed: not its tests)
import test_team_balance as ttb  # noqa: E402

lf = login_flow


class JoinWait(unittest.TestCase):
    setUp_base = trw.RequeueWait.setUp
    countdown = trw.RequeueWait.countdown

    def setUp(self):
        self.setUp_base()
        self.addCleanup(matchstate.MATCH.players.clear)
        # a Team Deathmatch under way on this server (another player in it)
        other = trw.FakeSession(b"R" * 16, 77)
        matchstate.MATCH.players[other.launch_id] = matchstate.Player(
            other.launch_id, other.account_id, "r", matchstate.FIRST_ENTITY, 0, other)
        lf._match_mode[other.launch_id] = 1
        self.addCleanup(lf._match_mode.pop, other.launch_id, None)
        lf._finished.discard(other.launch_id)

    def test_into_a_match_under_way_everyone_waits_the_same(self):
        fresh = trw.FakeSession(b"G" * 16, 8)
        self.assertEqual(self.countdown(fresh), lf.JOIN_WAIT_SECONDS)
        back = trw.FakeSession(b"H" * 16, 9)
        lf._exit_game_at[back.launch_id] = time.monotonic() - 3          # straight from a match: was 30
        self.assertEqual(self.countdown(back), lf.JOIN_WAIT_SECONDS)

    def test_switched_off_as_before(self):
        self.settings["requeue_join_same"] = False
        back = trw.FakeSession(b"I" * 16, 10)
        lf._exit_game_at[back.launch_id] = time.monotonic() - 3
        self.assertEqual(self.countdown(back), 30)

    def test_a_new_room_keeps_the_requeue_wait(self):
        matchstate.MATCH.players.clear()                                  # nothing under way
        back = trw.FakeSession(b"J" * 16, 11)
        lf._exit_game_at[back.launch_id] = time.monotonic() - 3
        self.assertTrue(28 <= self.countdown(back) <= 30)


class SkillBalance(unittest.TestCase):
    setUp_base = ttb.TeamBalance.setUp

    def setUp(self):
        self.setUp_base()
        self.settings = {"team_balance_skill": True}
        self.kds = {1: 2.6, 2: 0.8, 3: 2.4, 4: 0.9, 5: 1.0, 6: 1.0}
        for name, new in (("match_settings", lambda: dict(self.settings)), ("_SKILL", {}), ("_COMING", {}),
                          ("progress_state", self.state)):
            p = mock.patch.object(lf, name, new)
            p.start()
            self.addCleanup(p.stop)

    def state(self, aid, cached_only=False, **kw):
        self.assertTrue(cached_only)                  # never a request to the main server here
        kd = self.kds.get(aid)
        if kd is None:
            return None
        deaths = 1000                                  # (the average added hardly shows)
        return {"record": {"recent": {"1": [[int(kd * deaths), deaths, 0, 0]]}}}

    def play(self, order, coming=True):
        """The teams of these accounts, joining in this order: {account: team}."""
        lf._COMING.clear()
        if coming:
            for a in order:
                lf.note_coming(a)
        others = []
        for a in order:
            others.append(ttb.P(a, lf.balanced_team(1, others, a)))
            lf._COMING.pop(a, None)
        return {p.account_id: p.team for p in others}

    def test_the_two_best_never_end_up_together(self):
        from itertools import permutations
        for order in permutations((1, 2, 3, 4)):
            t = self.play(order)
            self.assertEqual(sum(t.values()), 2, order)
            self.assertNotEqual(t[1], t[3], order)

    def test_nor_among_six(self):
        from itertools import permutations
        bad = 0
        orders = list(permutations((1, 2, 3, 4, 5, 6)))[::7]
        for order in orders:
            t = self.play(order)
            self.assertEqual(sum(t.values()), 3, order)
            bad += t[1] == t[3]
        print("six:", bad, "of", len(orders))
        self.assertEqual(bad, 0, len(orders))

    def test_the_second_and_third_without_knowing_who_comes(self):
        t = self.play((1, 2, 3, 4), coming=False)
        self.assertNotEqual(t[1], t[3])

    def test_someone_who_never_comes_is_not_waited_for(self):
        lf._COMING[3] = time.monotonic() - lf.COMING_SECONDS - 1
        self.assertEqual(lf._coming(), [])
        lf.note_coming(4)
        self.assertEqual(lf._coming(), [4])

    def test_off_by_default_as_before(self):
        self.settings = {}
        P = ttb.P
        self.assertEqual(lf.balanced_team(1, [P(1, 1), P(2, 0)], 3), 1)      # EDEN on a full tie

    def test_score_and_player_count_still_come_first(self):
        P = ttb.P
        self.assertEqual(lf.balanced_team(1, [P(1, 1), P(2, 0), P(4, 0)], 3), 1)     # fewer players
        self.scores = {0: 30, 1: 10}
        self.assertEqual(lf.balanced_team(1, [P(1, 1), P(2, 0)], 3), 1)             # behind on score

    def test_small_gaps_and_unknown_players_fall_through(self):
        P = ttb.P
        self.kds.update({1: 1.1, 2: 1.0})
        self.kills = {1: 9, 2: 2}
        self.assertEqual(lf.balanced_team(1, [P(1, 1), P(2, 0)], 999), 0)            # the kills decide
        self.assertEqual(lf._skill_of(999), 1.0)

    def test_what_counts_as_strength(self):
        rec = {"record": {"recent": {"1": [[30, 10, 0, 0]] * 3, "48": [[0, 90, 0, 0]], "55": [[36, 1, 0, 0]],
                                     "5": [["x"], [5, 5, 0, 0]]}}}
        self.assertAlmostEqual(lf.recent_kd(rec), (90 + 15) / (30 + 15))           # normal modes alone; a bad row ends its mode
        self.assertEqual(lf.recent_kd({}), 1.0)
        self.assertEqual(lf.recent_kd({"record": {"recent": {"2": [[900, 1, 0, 0]]}}}), lf.SKILL_MAX)

    def test_the_ranked_rating_is_not_asked(self):
        with mock.patch.object(lf.ratings, "get", side_effect=AssertionError("asked")):
            self.play((1, 2, 3, 4))


if __name__ == "__main__":
    unittest.main()
