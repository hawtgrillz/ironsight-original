# SPDX-License-Identifier: AGPL-3.0-only
"""Bots don't climb where a barrel they'd need is gone (Nov 7, Duel
crates thread)."""
import json
import os
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import bots  # noqa: E402
from sightline_dev import login_flow as lf  # noqa: E402

KEY = bytes.fromhex("00000000483e1751")


class Fixture(unittest.TestCase):
    def setUp(self):
        self.saved = (dict(lf._STATIC), dict(lf._MATCH_INFO), dict(lf.BARREL_POS))
        for name, value in (("current_map", lambda: 1023),
                            ("match_settings", lambda: dict(self.settings))):
            self.addCleanup(setattr, lf, name, getattr(lf, name))
            setattr(lf, name, value)
        self.settings = {}
        lf._barrel_link_cache.clear()
        lf._glass_link_cache.clear()
        lf._MATCH_INFO["started_at"] = 123.0
        lf._STATIC.clear()
        lf._STATIC["_match"] = 123.0

    def tearDown(self):
        lf._STATIC.clear(); lf._STATIC.update(self.saved[0])
        lf._MATCH_INFO.clear(); lf._MATCH_INFO.update(self.saved[1])
        lf.BARREL_POS.clear(); lf.BARREL_POS.update(self.saved[2])
        lf._barrel_link_cache.clear()
        lf._glass_link_cache.clear()
        bots.set_nav(None)
        bots._STATE["bots"].clear()

    def blow(self, key=KEY):
        lf._STATIC[key] = 0.0


class BarrelClimb(Fixture):
    def setUp(self):
        super().setUp()
        lf.BARREL_POS["1023"] = {KEY: (0.0, 11.0, 0.0)}
        # 0 floor by the barrel, 1 in the air over it (the jump off it),
        # 2 the crate top, 3 the floor further off, 4 a low step by the
        # barrel, 5 another crate the jump from 2 reaches over the barrel
        bots.set_nav({"nodes": [[-150, 20, 50], [-50, 215, 50], [100, 270, 50], [-400, 20, 50],
                                [60, 100, -60], [200, 400, -40]],
                      "edges": [[1, 3, 4], [0, 2], [1, 5], [0], [0], [2]]})

    def test_the_links(self):
        got = lf.barrel_links(1023, bots._NAV["nodes"], bots._NAV["edges"])
        # only floor -> air: not the step (90 cm), nor crate to crate over it
        self.assertEqual(got, {(0, 1): KEY})

    def test_up_while_it_stands(self):
        self.assertEqual(bots._route(0, 2), [0, 1, 2])
        self.assertEqual(bots._route(3, 5), [3, 0, 1, 2, 5])

    def test_no_way_up_once_it_is_blown_up(self):
        self.blow()
        self.assertEqual(bots._route(0, 2), [])
        self.assertEqual(bots._route(2, 3), [2, 1, 0, 3])       # down is fine

    def test_back_the_next_round_or_match(self):
        self.blow()
        lf.reset_breakables()
        self.assertEqual(bots._route(0, 2), [0, 1, 2])
        self.blow()
        lf._MATCH_INFO["started_at"] = 456.0                     # nothing hit yet this match
        self.assertEqual(bots._route(0, 2), [0, 1, 2])

    def test_setting(self):
        self.settings["barrel_climbs"] = False
        self.blow()
        self.assertEqual(bots._route(0, 2), [0, 1, 2])

    def test_a_bot_on_its_way_up_turns_back(self):
        bots._STATE["bots"].clear()
        bots._STATE["bots"][0x7001] = {"pos": [-390, 20, 50], "path": [0, 1, 2]}
        bots._STATE["bots"][0x7002] = {"pos": [100, 270, 50], "path": [1, 0, 3]}
        self.blow()
        lf._barrel_down(KEY)
        self.assertEqual(bots._STATE["bots"][0x7001]["path"], [])
        self.assertEqual(bots._STATE["bots"][0x7002]["path"], [1, 0, 3])

    def test_the_shot_that_blows_it(self):
        dropped = []
        self.addCleanup(setattr, lf, "_barrel_down", lf._barrel_down)
        lf._barrel_down = dropped.append
        self.addCleanup(setattr, lf, "barrel_blast", lf.barrel_blast)
        lf.barrel_blast = lambda shooter, at, gun=None, key=None: []
        lf._STATIC[KEY] = 5.0
        inner = b"\x9d" + (0x2001).to_bytes(4, "little") + KEY + (0).to_bytes(2, "little") + bytes(12)
        lf.static_hit(inner)
        self.assertEqual(dropped, [KEY])
        lf.static_hit(inner)                                     # gone already: once
        self.assertEqual(dropped, [KEY])


ROOT = Path(__file__).resolve().parents[1] / "sightline_dev"


@unittest.skipUnless((ROOT / "map_nav.json").exists() and (ROOT / "map_sight" / "duel.bin").exists(),
                     "no Duel nav or grid")
class DuelMiddle(Fixture):
    """The real thing: Duel's paths onto the middle crates, as a match loads
    them (login_flow._setup_bots)."""
    def setUp(self):
        super().setUp()
        nav = json.loads((ROOT / "map_nav.json").read_text())["duel"]
        bots.set_nav({"nodes": [list(n) for n in nav["nodes"]], "edges": [list(e) for e in nav["edges"]]})
        self.addCleanup(bots._STATE.__setitem__, "climbs", bots._STATE.get("climbs"))
        bots._STATE["climbs"] = lf.map_climbs("duel")
        self.addCleanup(bots.set_walkgrid, None)
        bots.set_walkgrid(json.loads((ROOT / "map_walkgrid.json").read_text()).get("duel"))
        bots.set_sight("duel")

    def middle(self):
        nodes = bots._NAV["nodes"]
        floor = [i for i, n in enumerate(nodes) if n[1] < 80 and abs(n[0]) < 700 and abs(n[2]) < 700]
        tops = [i for i, n in enumerate(nodes) if n[1] > 250 and abs(n[0]) < 700 and abs(n[2]) < 700]
        return floor, tops

    def routes_up(self, links):
        floor, tops = self.middle()
        out = []
        for f in floor:
            for t in tops:
                r = bots._route(f, t)
                if r and any(step in links for step in zip(r, r[1:])):
                    out.append(r)
        return out

    def test_the_drum_by_the_north_west_stack(self):
        got = lf.barrel_links(1023, bots._NAV["nodes"], bots._NAV["edges"])
        self.assertEqual(len(got), 2)
        self.assertEqual(set(got.values()), {KEY})
        self.assertEqual(len({v for _u, v in got}), 1)          # up to its point in the air
        self.assertTrue(self.routes_up(got))                     # used while it stands

    def test_once_it_is_gone_up_by_the_ramps_only(self):
        got = lf.barrel_links(1023, bots._NAV["nodes"], bots._NAV["edges"])
        self.blow()
        self.assertEqual(self.routes_up(got), [])
        floor, tops = self.middle()
        self.assertTrue(bots._route(floor[0], tops[0]))          # the tilted container, still
        self.assertTrue(all(bots._route(t, floor[0]) for t in tops[:5]))     # and down

    def test_the_other_barrel_changes_nothing(self):
        got = lf.barrel_links(1023, bots._NAV["nodes"], bots._NAV["edges"])
        self.blow(bytes.fromhex("000000c0473e1751"))
        self.assertTrue(self.routes_up(got))


if __name__ == "__main__":
    unittest.main()
