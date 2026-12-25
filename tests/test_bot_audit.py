# SPDX-License-Identifier: AGPL-3.0-only
"""The bot check (Nov 26, the owner; a player, a bot shooting from the open air):
bot_air when a living bot stands more than AUDIT_AIR_CM over the 3D grid's floor (once per 2 m cell a
match), bot_stuck when one stays on a spot for AUDIT_STUCK_S without a target; at most AUDIT_LOGGED each."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import bots  # noqa: E402

KEYS = ("audit_log_hook", "audit", "sight3d", "paused", "finished", "jump_logs", "sight3d_error",
        "movers_hook", "nav_heights_hook")


class FloorAtZero:
    def floor_below(self, x, y, z, drop):
        return 0.0 if 0.0 <= y <= drop else None


class BotAudit(unittest.TestCase):
    def setUp(self):
        self.saved_bots = dict(bots._STATE["bots"])
        had = {k: k in bots._STATE for k in KEYS}
        old = {k: bots._STATE.get(k) for k in KEYS}

        def restore():
            bots._STATE["bots"].clear()
            bots._STATE["bots"].update(self.saved_bots)
            for k in KEYS:
                if had[k]:
                    bots._STATE[k] = old[k]
                else:
                    bots._STATE.pop(k, None)
        self.addCleanup(restore)
        bots._STATE["bots"].clear()
        self.lines = []
        bots._STATE["audit_log_hook"] = lambda **kw: self.lines.append(kw)
        bots._STATE["audit"] = {"air": set(), "air_n": 0, "stuck": {}, "stuck_n": 0}
        bots._STATE["sight3d"] = FloorAtZero()
        bots._STATE["paused"] = False
        bots._STATE["finished"] = False
        bots._STATE["movers_hook"] = None
        bots._STATE["nav_heights_hook"] = None

    def bot(self, ent=7001, pos=(100.0, 0.0, 100.0), **kw):
        b = {"hp": 100.0, "pos": list(pos), "path": [], "target": None, "moving": False}
        b.update(kw)
        bots._STATE["bots"][ent] = b
        return b

    def of(self, what):
        return [ln for ln in self.lines if ln["what"] == what]

    def test_on_the_floor_nothing(self):
        self.bot(pos=(100.0, 50.0, 100.0))
        bots._audit_bots(1000.0)
        self.assertEqual(self.of("air"), [])

    def test_in_the_air_once_per_cell(self):
        self.bot(pos=(100.0, 584.0, 100.0), moving=True, path=[1, 2])
        bots._audit_bots(1000.0)
        bots._audit_bots(1010.0)
        air = self.of("air")
        self.assertEqual(len(air), 1)
        self.assertEqual(air[0]["gap"], 584)
        self.assertEqual(air[0]["pos"], [100, 584, 100])
        self.assertTrue(air[0]["moving"])
        self.assertEqual(air[0]["path"], 2)
        bots._STATE["bots"][7001]["pos"] = [900.0, 584.0, 100.0]     # another cell
        bots._audit_bots(1020.0)
        self.assertEqual(len(self.of("air")), 2)

    def test_not_on_a_ladder(self):
        self.bot(pos=(100.0, 584.0, 100.0), climb=True)
        bots._audit_bots(1000.0)
        self.assertEqual(self.of("air"), [])

    def test_dead_knocked_and_statues_are_left_alone(self):
        self.bot(7001, pos=(100.0, 584.0, 100.0), hp=0)
        self.bot(7002, pos=(300.0, 584.0, 100.0), knocked=True)
        self.bot(7003, pos=(500.0, 584.0, 100.0), statue=True)
        for t in (1000.0, 1070.0):
            bots._audit_bots(t)
        self.assertEqual(self.lines, [])

    def test_stuck_after_a_minute(self):
        self.bot(pos=(100.0, 0.0, 100.0))
        bots._audit_bots(1000.0)
        bots._audit_bots(1030.0)
        self.assertEqual(self.of("stuck"), [])
        bots._STATE["bots"][7001]["pos"] = [140.0, 0.0, 120.0]      # shuffling on the spot
        bots._audit_bots(1061.0)
        stuck = self.of("stuck")
        self.assertEqual(len(stuck), 1)
        self.assertEqual(stuck[0]["secs"], 61)
        bots._audit_bots(1200.0)
        self.assertEqual(len(self.of("stuck")), 1)                  # once a stay

    def test_walking_on_is_not_stuck(self):
        b = self.bot(pos=(100.0, 0.0, 100.0))
        for i, t in enumerate((1000.0, 1030.0, 1061.0, 1090.0)):
            b["pos"] = [100.0 + 300.0 * i, 0.0, 100.0]
            bots._audit_bots(t)
        self.assertEqual(self.of("stuck"), [])

    def test_fighting_from_a_spot_waits_for_the_target_to_go(self):
        b = self.bot(pos=(100.0, 0.0, 100.0), target=1234)
        bots._audit_bots(1000.0)
        bots._audit_bots(1070.0)
        self.assertEqual(self.of("stuck"), [])
        b["target"] = None
        bots._audit_bots(1080.0)
        self.assertEqual(len(self.of("stuck")), 1)

    def test_nothing_while_paused(self):
        self.bot(pos=(100.0, 584.0, 100.0))
        bots._STATE["paused"] = True
        bots._audit_bots(1000.0)
        bots._audit_bots(1070.0)
        self.assertEqual(self.lines, [])

    def test_at_most_a_few_a_match(self):
        for i in range(bots.AUDIT_LOGGED + 5):
            self.bot(7000 + i, pos=(1000.0 * i, 584.0, 100.0))
        bots._audit_bots(1000.0)
        self.assertEqual(len(self.of("air")), bots.AUDIT_LOGGED)

    def test_a_new_match_starts_the_counts_again(self):
        bots._STATE["audit"]["air_n"] = bots.AUDIT_LOGGED
        bots._STATE["jump_logs"] = bots.JUMP_LOGGED
        saved_nav = dict(bots._NAV)
        self.addCleanup(lambda: (bots._NAV.clear(), bots._NAV.update(saved_nav)))
        bots._NAV.clear()
        bots.set_sight(None)
        self.assertEqual(bots._STATE["audit"]["air_n"], 0)
        self.assertEqual(bots._STATE["jump_logs"], 0)

    # Nov 29: the first 30 h on one server were nearly all bots that weren't in the air.
    def test_feet_a_little_into_the_floor(self):
        class FloorAt600:
            def floor_below(self, x, y, z, drop):
                return 600.0 if y >= 600.0 else None
        bots._STATE["sight3d"] = FloorAt600()
        self.bot(pos=(100.0, 585.0, 100.0), moving=True)        # 15 cm into its top voxel (Dam, Cruise)
        bots._audit_bots(1000.0)
        self.assertEqual(self.of("air"), [])

    def test_a_moving_parts_floor_counts(self):
        class Deck:
            def floor_below(self, x, y, z, drop):
                return 730.0 if x > 1000.0 and y >= 730.0 else None
        bots._STATE["movers_hook"] = lambda: [Deck(), (-50.0, 50.0, 0.0, 400.0, 2950.0, 3050.0)]
        self.bot(7001, pos=(1468.0, 738.0, -841.0), moving=True)     # Oceanfront's ship
        self.bot(7002, pos=(0.0, 410.0, 3000.0))                      # on a box's top
        self.bot(7003, pos=(-3000.0, 738.0, 100.0))                   # neither: in the air
        bots._audit_bots(1000.0)
        self.assertEqual([ln["bot"] for ln in self.of("air")], [7003])

    def test_not_riding_a_lift(self):
        self.bot(7001, pos=(100.0, 584.0, 100.0), elev=1)
        self.bot(7002, pos=(900.0, 584.0, 100.0), fall_t=999.0)        # falling: on its way down
        bots._audit_bots(1000.0)
        self.assertEqual(self.of("air"), [])

    def test_not_at_a_point_that_moves(self):
        saved = bots._NAV.get("nodes", None)
        had = "nodes" in bots._NAV
        self.addCleanup(lambda: bots._NAV.__setitem__("nodes", saved) if had else bots._NAV.pop("nodes", None))
        bots._NAV["nodes"] = [[-763.0, 321.0, -200.0], [5000.0, 600.0, 5000.0]]
        bots._STATE["nav_heights_hook"] = lambda: {0: 171.0}            # Ironwork's press up: the bed
        self.bot(7001, pos=(-700.0, 171.0, -150.0), moving=True)
        self.bot(7002, pos=(5000.0, 600.0, 5000.0))                       # a fixed point in the air
        bots._audit_bots(1000.0)
        self.assertEqual([ln["bot"] for ln in self.of("air")], [7002])

    def test_the_ship_grid_has_a_floor(self):
        from sightline_dev import hazards

        class G:
            def floor_below(self, x, y, z, d):
                return 99.0 if x == 15.0 else None
        self.assertEqual(hazards.Shifted(G(), 10.0).floor_below(5.0, 0.0, 0.0, 10.0), 99.0)

    def test_the_server_logs_them(self):
        with open(os.path.join(os.path.dirname(__file__), "..", "sightline_dev", "login_flow.py"),
                  encoding="utf-8") as fh:
            src = fh.read()
        self.assertIn('bots._STATE["audit_log_hook"]', src)
        self.assertIn('"log_bot_audit"', src)


if __name__ == "__main__":
    unittest.main()
