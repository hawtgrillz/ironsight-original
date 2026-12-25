# SPDX-License-Identifier: AGPL-3.0-only
"""Oceanfront's docked bow joined to the rest of the deck (Dec 17, the 100% list "Oceanfront: bots before and after
the ship docks"): hazards.SHIP_DECK_JOINS, added to the bots' graph by login_flow.map_nav, closed until
the ship docks. Every bow point reachable once it has docked, no deck point before (but the middle bridge's while it
is out), the joins survive the load's wall checks, "bot_deck_joins": false goes back, other maps untouched.
(Dec 17) The open container on bone con_01 and the stern's points by con_07 joined the same way, once
tools/oceanfront_ship.py hung each container on its own bone (tests/test_oceanfront_containers.py)."""
import json
from pathlib import Path
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import bots, hazards  # noqa: E402
from sightline_dev import login_flow as lf  # noqa: E402

ROOT = Path(__file__).resolve().parents[1] / "sightline_dev"
START = 1000.0
CUT_OFF_BEFORE = {                                            # the groups the joins reach, by where they are (x, z)
    "bow": ((1200.0, 1823.0), (-1000.0, 1000.0)),
    "container": ((-170.0, -15.0), (-600.0, -140.0)),       # inside the open container (con_01)
    "stern": ((-2730.0, -2640.0), (-460.0, -240.0)),          # by con_07
}
BOW_X = (1200.0, 1823.0)   # the bow's 23 path points are at x 1,226-1,676 (a platform at x ~1,108, 110 cm up, and the
                          # deck's others at x 950 and less are reached already;
                          # the docked ship ends at x 1,823, the quay's points past gate 3 are at x ~2,100)
ORIGINAL = json.loads((ROOT / "original_settings.json").read_text()) if (ROOT / "original_settings.json").exists() else {}


def _load(settings):
    s = dict(settings, nav_prune_cache=False)
    lf._NAV_MERGED.clear()
    with mock.patch.object(lf, "match_settings", lambda: s):
        bots.set_extras(s)
        bots.set_nav(lf.map_nav("oceanfront"))
        bots._STATE["climbs"] = lf.map_climbs("oceanfront")
        bots._STATE["map_name"] = "oceanfront"
        bots.set_walkgrid(json.loads((ROOT / "map_walkgrid.json").read_text()).get("oceanfront"))
        bots.set_sight("oceanfront")
    return bots._NAV["nodes"], bots._NAV["edges"]


@unittest.skipUnless((ROOT / "map_nav.json").exists() and (ROOT / "map_sight" / "oceanfront.bin").exists()
                     and (ROOT / "map_sight" / "oceanfront_ship.bin").exists(), "no Oceanfront data")
class OceanfrontDeckJoins(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.saved_s = dict(hazards._S)
        cls.saved_extras = dict(bots._STATE)
        cls.nodes, cls.edges = _load(ORIGINAL)
        cls.deck = set(hazards.deck_nodes(1007, cls.nodes))
        cls.bow = {i for i in cls.deck if BOW_X[0] < cls.nodes[i][0] < BOW_X[1]}

    @classmethod
    def tearDownClass(cls):
        hazards._S.clear()
        hazards._S.update(cls.saved_s)
        hazards._ship_links_cache.clear()
        hazards._gate_links_cache.clear()
        lf._NAV_MERGED.clear()
        bots.set_walkgrid(None)
        bots.set_nav(None)
        for k in ("climbs", "map_name"):
            bots._STATE[k] = cls.saved_extras.get(k)
        bots.set_extras({})

    def setUp(self):
        hazards._S.clear()
        hazards._ship_links_cache.clear()
        hazards._gate_links_cache.clear()

    def sail(self):
        hazards.on_sent(1007, [b"\x98" + bytes([len(hazards.SHIPS[1007]["start"])]) + hazards.SHIPS[1007]["start"]],
                        now=START)

    def closed(self, t, nodes=None, edges=None):
        """What the bots' hook closes on Oceanfront at t s after the ship set off (None: it hasn't)."""
        nodes, edges = nodes or self.nodes, edges or self.edges
        hazards._ship_links_cache.clear()
        hazards._gate_links_cache.clear()
        now = START + (t if t is not None else 0.0)
        out = set(hazards.ship_blocked_links(1007, nodes, edges, now=now, gangway_times=True))
        out |= hazards.ship_lane_links(1007, nodes, edges, now=now)
        out |= hazards.gate_blocked_links(1007, nodes, edges, now=now)
        return out

    def main_network(self, closed, nodes=None, edges=None):
        """The largest set of points a bot reaches from somewhere off the deck."""
        nodes, edges = nodes or self.nodes, edges or self.edges
        deck = hazards.deck_nodes(1007, nodes)
        best = set()
        for s0 in range(0, len(nodes), 23):
            if s0 in deck or s0 in best:
                continue
            seen, todo = {s0}, [s0]
            while todo:
                u = todo.pop()
                for v in edges[u]:
                    if v not in seen and (u, v) not in closed:
                        seen.add(v)
                        todo.append(v)
            if len(seen) > len(best):
                best = seen
        return best

    def test_joins_found_and_kept_by_the_load_checks(self):
        pairs = hazards.deck_join_pairs(1007, self.nodes)
        self.assertEqual(len(pairs), len(hazards.SHIP_DECK_JOINS[1007]))
        for u, v in pairs:
            self.assertIn(v, self.edges[u])          # survived prune_nav's walls and the climbs rule, both ways
            self.assertIn(u, self.edges[v])
            ends = [self.group_of(self.nodes[i]) for i in (u, v)]
            self.assertEqual(sum(e is not None for e in ends), 1, ends)   # one end in a cut-off group, one on the deck

    def test_closed_until_the_ship_docks(self):
        joins = hazards.deck_join_links(1007, self.nodes)
        self.assertTrue(joins <= self.closed(None))                    # no ship heard yet this round
        self.sail()
        open_bridge = set(hazards._walkways_open(1007, self.nodes, 10.0, True))
        for t in (10.0, 40.0, 69.0):
            closed = self.closed(t)
            self.assertTrue(joins <= closed, t)
            reached = self.main_network(closed) & self.deck
            self.assertTrue(reached <= open_bridge, (t, sorted(reached - open_bridge)))
            self.assertFalse(reached & self.bow, t)

    def test_every_bow_point_reachable_once_docked(self):
        self.assertEqual(len(self.bow), 23)
        joins = hazards.deck_join_links(1007, self.nodes)
        self.sail()
        for t in (72.0, 100.0, 184.0, 186.0, 300.0):        # docked; the crane done at 185 s
            closed = self.closed(t)
            self.assertFalse(joins & closed, t)
            missing = self.bow - self.main_network(closed)
            self.assertFalse(missing, (t, sorted(missing)))

    def test_deck_left_out_after_unloading(self):
        # 45 deck points were out of reach once unloaded; the bow's 23 join, and the open container's 10
        # and the stern's 6. The 6 left: points inside the ship's solid or under its deck, the middle bridge's (gone
        # at 41 s)
        self.sail()
        missing = self.deck - self.main_network(self.closed(200.0))
        self.assertEqual(len(missing), 6)
        self.assertFalse({i for i in missing if self.group_of(self.nodes[i]) is not None})

    @staticmethod
    def group_of(p):
        for name, ((x0, x1), (z0, z1)) in CUT_OFF_BEFORE.items():
            if x0 < p[0] < x1 and z0 < p[2] < z1 and p[1] > 500:
                return name
        return None

    def test_our_servers_settings_too(self):
        nodes, edges = _load({})                # our servers' defaults (gangway times off)
        try:
            bow = {i for i in hazards.deck_nodes(1007, nodes) if BOW_X[0] < nodes[i][0] < BOW_X[1]}
            self.sail()
            hazards._ship_links_cache.clear()
            closed = set(hazards.ship_blocked_links(1007, nodes, edges, now=START + 200.0))
            closed |= hazards.gate_blocked_links(1007, nodes, edges, now=START + 200.0)
            self.assertFalse(bow - self.main_network(closed, nodes, edges))
        finally:
            type(self).nodes, type(self).edges = _load(ORIGINAL)

    def test_setting_off_goes_back(self):
        nodes, edges = _load(dict(ORIGINAL, bot_deck_joins=False))
        try:
            self.assertFalse(any(v in edges[u] for u, v in hazards.deck_join_pairs(1007, nodes)))
            self.sail()
            bow = {i for i in hazards.deck_nodes(1007, nodes) if BOW_X[0] < nodes[i][0] < BOW_X[1]}
            self.assertEqual(len(bow - self.main_network(self.closed(200.0, nodes, edges), nodes, edges)), 23)
        finally:
            type(self).nodes, type(self).edges = _load(ORIGINAL)

    def test_other_maps_untouched(self):
        for name in ("hide", "tower", "dam"):
            s = dict(ORIGINAL)
            lf._NAV_MERGED.clear()
            with mock.patch.object(lf, "match_settings", lambda: dict(s, bot_deck_joins=True)):
                on = lf.map_nav(name)
            lf._NAV_MERGED.clear()
            with mock.patch.object(lf, "match_settings", lambda: dict(s, bot_deck_joins=False)):
                off = lf.map_nav(name)
            self.assertEqual(on["edges"], off["edges"], name)
            self.assertEqual(on["nodes"], off["nodes"], name)
        lf._NAV_MERGED.clear()

    def test_the_hook_closes_them_before_docking(self):
        # the bots' own hook (login_flow._links_through_whole_glass) carries the joins' closing with the ship's
        src = (ROOT / "login_flow.py").read_text()
        self.assertIn("hazards.ship_blocked_links(current_map(), nodes, edges", src)
        self.assertIn('ms.get("bot_deck_joins", True)', src)


if __name__ == "__main__":
    unittest.main()
