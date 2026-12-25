# SPDX-License-Identifier: AGPL-3.0-only
"""Nov 20, a player's report. With tdm_spawn_flip (bots._STATE["spawn_flip"]) a team with half of
its living enemies on its own half (at least SPAWN_FLIP_MIN) respawns on the enemies' half, until fewer than a third
are there (three didn't flip it, two flipped it back)."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import bots, login_flow as lf  # noqa: E402
from tests.test_spawn_sides import A, B, ALL  # noqa: E402


class Flip(unittest.TestCase):
    def setUp(self):
        self.pool = lf._side_respawns({"team_a": A, "team_b": B, "all": ALL})
        saved_players = dict(bots._PLAYERS)
        saved_bots = dict(bots._STATE["bots"])
        saved = {k: bots._STATE.get(k) for k in ("spawn_flip", "spawn_flips", "fixed_respawn", "flip_on",
                                                 "flip_checks", "flip_enter", "flip_leave", "flip_log_hook")}
        reserved = dict(bots._RESERVED)

        def restore():
            bots._PLAYERS.clear(); bots._PLAYERS.update(saved_players)
            bots._STATE["bots"].clear(); bots._STATE["bots"].update(saved_bots)
            bots._RESERVED.clear(); bots._RESERVED.update(reserved)
            for k, v in saved.items():
                if v is None:
                    bots._STATE.pop(k, None)
                else:
                    bots._STATE[k] = v
        self.addCleanup(restore)
        bots._PLAYERS.clear(); bots._STATE["bots"].clear(); bots._RESERVED.clear()
        bots._STATE["fixed_respawn"] = False
        bots._STATE["flip_on"] = {}
        for k in ("flip_enter", "flip_leave", "flip_log_hook"):
            bots._STATE.pop(k, None)
        self.checks = []
        bots._STATE["flip_checks"] = 0
        bots._STATE["flip_log_hook"] = lambda **kw: self.checks.append(kw)

    def enemies_of_b_at(self, *xs):
        # team 1 (team_a, the west half, x < 0) players standing at x
        for i, x in enumerate(xs):
            bots._PLAYERS[0x9000 + i] = {"team": 1, "dead": False, "pos": [x, 0.0, 200.0], "hp": 100}

    def test_off_no_flip(self):
        bots._STATE["spawn_flip"] = False
        self.enemies_of_b_at(3500.0, 4000.0)
        self.assertIsNone(bots._flipped(0, self.pool, bots.respawn_points(self.pool, 0)))

    def test_all_enemies_on_its_half_flips(self):
        bots._STATE["spawn_flip"] = True
        bots._STATE["spawn_flips"] = 0
        self.enemies_of_b_at(3500.0, 4000.0, 2500.0)
        out = bots._flipped(0, self.pool, bots.respawn_points(self.pool, 0))
        self.assertEqual(out, self.pool["re_a"])
        self.assertEqual(bots._STATE["spawn_flips"], 1)
        pos = bots.pick_respawn(0, self.pool, 0x7777)
        self.assertLess(pos[0], 0)          # team 0 (team_b) respawned on the west half

    def test_two_of_three_on_its_half_flips(self):
        # A player: with bots on the pushing side some always wander at home; two thirds is enough
        bots._STATE["spawn_flip"] = True
        self.enemies_of_b_at(3500.0, 4000.0, -3500.0)
        self.assertEqual(bots._flipped(0, self.pool, bots.respawn_points(self.pool, 0)), self.pool["re_a"])

    def test_half_on_its_half_flips(self):
        # A player's report
        bots._STATE["spawn_flip"] = True
        self.enemies_of_b_at(3500.0, 4000.0, 3000.0, -3500.0, -4000.0, -4500.0)
        self.assertEqual(bots._flipped(0, self.pool, bots.respawn_points(self.pool, 0)), self.pool["re_a"])
        self.assertEqual(self.checks[-1], {"team": 0, "here": 3, "enemies": 6, "was": False, "flipped": True})

    def test_a_couple_coming_home_does_not_flip_it_back(self):
        bots._STATE["spawn_flip"] = True
        self.enemies_of_b_at(3500.0, 4000.0, 3000.0, 2500.0, 2000.0, -4500.0)
        pts = bots.respawn_points(self.pool, 0)
        self.assertIsNotNone(bots._flipped(0, self.pool, pts))
        bots._PLAYERS[0x9003]["pos"][0] = -3000.0          # two of them go home: 3 of 6 still here
        bots._PLAYERS[0x9004]["pos"][0] = -3500.0
        self.assertIsNotNone(bots._flipped(0, self.pool, pts))
        bots._PLAYERS[0x9002]["pos"][0] = -2500.0          # 2 of 6: still a third
        self.assertIsNotNone(bots._flipped(0, self.pool, pts))
        bots._PLAYERS[0x9001]["pos"][0] = -2000.0          # 1 of 6: back
        self.assertIsNone(bots._flipped(0, self.pool, pts))
        self.enemies_of_b_at(3500.0, 4000.0, -3000.0, -3500.0, -2000.0, -2500.0)   # 2 of 6 again: not enough to enter
        self.assertIsNone(bots._flipped(0, self.pool, pts))

    def test_less_than_half_no_flip(self):
        bots._STATE["spawn_flip"] = True
        self.enemies_of_b_at(3500.0, 4000.0, -3500.0, -4000.0, -4500.0)
        self.assertIsNone(bots._flipped(0, self.pool, bots.respawn_points(self.pool, 0)))

    def test_a_lone_enemy_is_not_enough(self):
        bots._STATE["spawn_flip"] = True
        self.enemies_of_b_at(3500.0)
        self.assertIsNone(bots._flipped(0, self.pool, bots.respawn_points(self.pool, 0)))


class Swap(unittest.TestCase):
    """Nov 25, a player (TDM): a report"""

    def setUp(self):
        self.pool = lf._side_respawns({"team_a": A, "team_b": B, "all": ALL})
        saved_players = dict(bots._PLAYERS)
        saved_bots = dict(bots._STATE["bots"])
        keys = ("spawn_flip", "spawn_swap", "swap_on", "swap_at", "swap_claim", "spawn_flips", "fixed_respawn", "flip_on",
                "flip_checks", "flip_enter", "flip_leave", "flip_log_hook")
        saved = {k: bots._STATE.get(k) for k in keys}
        reserved = dict(bots._RESERVED)

        def restore():
            bots._PLAYERS.clear(); bots._PLAYERS.update(saved_players)
            bots._STATE["bots"].clear(); bots._STATE["bots"].update(saved_bots)
            bots._RESERVED.clear(); bots._RESERVED.update(reserved)
            for k, v in saved.items():
                if v is None:
                    bots._STATE.pop(k, None)
                else:
                    bots._STATE[k] = v
        self.addCleanup(restore)
        bots._PLAYERS.clear(); bots._STATE["bots"].clear(); bots._RESERVED.clear()
        bots._STATE.update({"fixed_respawn": False, "flip_on": {}, "spawn_flip": True, "spawn_swap": True,
                            "swap_on": False, "swap_at": -1e9, "swap_claim": {}, "spawn_flips": 0,
                            "flip_checks": 0})
        for k in ("flip_enter", "flip_leave"):
            bots._STATE.pop(k, None)
        self.checks = []
        bots._STATE["flip_log_hook"] = lambda **kw: self.checks.append(kw)
        self.n = 0

    def put(self, team, *xs):
        for x in xs:
            self.n += 1
            bots._PLAYERS[0x9000 + self.n] = {"team": team, "dead": False, "pos": [x, 0.0, 200.0], "hp": 100}

    def side(self, team, me=0x7777):
        # the half's points the respawn picks from (pick_respawn's camp fallback aside: this test map is 100 m wide)
        pts = bots.respawn_points(self.pool, team)
        return (bots._flipped(team, self.pool, pts, me) or pts)[0][0]

    def test_camp_fallback_follows_the_swap(self):
        # swapped, team 0's every-point fallback leaves out the east base (team 1's now), not its old west one
        self.put(1, 3500.0, 4000.0)
        self.assertLess(self.side(0), 0)
        for x in (-3000.0, -2900.0, -3100.0):       # team 1 players camping team 0's new (west) points
            self.put(1, x)
        pos = bots.pick_respawn(0, self.pool, 0x7777)
        self.assertNotIn(pos, [list(p) for p in self.pool.get("team_b", [])] + [list(p) for p in self.pool.get("re_b", [])])

    def test_cleared_half_swaps_both_teams_at_once(self):
        # team 1 (west) has 2 of its 6 in team 0's half (east) and team 0 has nobody left there
        self.put(1, 3500.0, 4000.0, -3500.0, -4000.0, -4500.0, -3000.0)
        self.put(0, -2000.0)
        self.assertLess(self.side(0), 0)            # team 0 now respawns west
        self.assertGreater(self.side(1), 0)         # and the next team 1 respawn east, on the half it took
        self.assertEqual(bots._STATE["spawn_flips"], 1)
        self.assertTrue(self.checks[-1]["swap"])

    def test_the_other_teams_respawn_swaps_too(self):
        # the first respawn after the clear is the attackers': they spawn on the taken half straight away
        self.put(1, 3500.0, 4000.0, -3500.0, -4000.0, -4500.0, -3000.0)
        self.assertGreater(self.side(1), 0)
        self.assertEqual(self.checks[-1]["half"], "theirs")

    def test_a_defender_at_home_and_few_attackers_no_swap(self):
        self.put(1, 3500.0, 4000.0, -3500.0, -4000.0, -4500.0, -3000.0)
        self.put(0, 4200.0)
        self.assertGreater(self.side(0), 0)
        self.assertLess(self.side(1), 0)
        self.assertFalse(bots._STATE["swap_on"])

    def test_half_of_the_attackers_swaps_even_with_defenders(self):
        self.put(1, 3500.0, 4000.0, 3000.0, -3500.0, -4000.0, -4500.0)
        self.put(0, 4200.0, 4400.0)
        self.assertLess(self.side(0), 0)

    def test_a_lone_attacker_is_not_enough(self):
        self.put(1, 3500.0, -3500.0)
        self.assertGreater(self.side(0), 0)

    def test_one_player_alone_on_a_cleared_half_takes_it_after_a_while(self):
        # A player's report
        self.put(1, 3500.0, -3500.0, -4000.0)
        self.assertGreater(self.side(0), 0)                   # just got there
        for k in list(bots._STATE["swap_claim"]):
            bots._STATE["swap_claim"][k] -= bots.SPAWN_SWAP_CLAIM_S
        self.assertLess(self.side(0), 0)                      # 3 s on it alone: theirs now
        self.assertGreater(self.side(1), 0)

    def test_a_defender_coming_back_breaks_the_claim(self):
        self.put(1, 3500.0, -3500.0)
        self.side(0)
        for k in list(bots._STATE["swap_claim"]):
            bots._STATE["swap_claim"][k] -= bots.SPAWN_SWAP_CLAIM_S
        self.put(0, 4200.0)                                   # one of team 0 home again
        self.assertGreater(self.side(0), 0)
        self.assertFalse(bots._STATE["swap_on"])

    def test_holds_then_swaps_back_the_same_way(self):
        self.put(1, 3500.0, 4000.0)
        self.assertLess(self.side(0), 0)
        for p in list(bots._PLAYERS.values()):
            p["pos"][0] = -p["pos"][0]               # team 1 swept back west: team 0's new half is cleared
        self.put(0, 4500.0)
        self.assertLess(self.side(0), 0)            # still held
        bots._STATE["swap_at"] -= bots.SPAWN_SWAP_HOLD_S
        self.assertGreater(self.side(0), 0)         # back east
        self.assertFalse(bots._STATE["swap_on"])

    def test_off_keeps_the_flip_rules(self):
        bots._STATE["spawn_swap"] = False
        self.put(1, 3500.0, 4000.0, -3500.0, -4000.0, -4500.0)
        self.assertGreater(self.side(0), 0)         # 2 of 5 is not half: the old rule stays


if __name__ == "__main__":
    unittest.main()
