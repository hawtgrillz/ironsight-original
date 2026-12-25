# SPDX-License-Identifier: AGPL-3.0-only
"""Cyborg supply drop (Nov 16).

Halfway through the round a launcher, a machine gun, two Health Grenades, a
syringe and two magazines land together 15-45 m from the nearest living
human, away from the cyborgs; each human is told how far it is
("cyborg_supply_drop").
"""

from pathlib import Path
import math
import random
import struct
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import cyborg, login_flow, matchstate  # noqa: E402

bots = login_flow.bots


class Supply(unittest.TestCase):
    def setUp(self):
        self.saved = (dict(cyborg.S), dict(bots._NAV), dict(bots._STATE.get("bots", {})))
        cyborg.reset(True)
        cyborg.S["first_at"] = 100.0
        # a line of path points every 10 m along x
        bots._NAV["nodes"] = [[x * 1000.0, 0.0, 0.0] for x in range(-10, 11)]
        matchstate.MATCH.players.clear()
        self.human = matchstate.Player(b"H" * 16, 11, "h", 0x2401, 0)
        self.borg = matchstate.Player(b"C" * 16, 12, "c", 0x2402, 1)
        for p in (self.human, self.borg):
            matchstate.MATCH.players[p.launch_id] = p
        bots._PLAYERS[0x2401] = {"pos": [0.0, 0.0, 0.0], "team": 1}
        bots._PLAYERS[0x2402] = {"pos": [-3000.0, 0.0, 0.0], "team": 0}
        self.humans = [("player", 0x2401, ("pid", 11))]
        self.cyborgs = [("player", 0x2402, ("pid", 12))]
        self.sent, self.pushed = [], []
        self.patches = [mock.patch.object(login_flow, "_broadcast", lambda msgs: self.sent.extend(msgs)),
                        mock.patch.object(login_flow, "_push_tcp", lambda p, msgs: self.pushed.append((p, msgs)))]
        for pt in self.patches:
            pt.start()

    def tearDown(self):
        for pt in self.patches:
            pt.stop()
        for e in (0x2401, 0x2402):
            bots._PLAYERS.pop(e, None)
        matchstate.MATCH.players.clear()
        cyborg.S.clear(); cyborg.S.update(self.saved[0])
        bots._NAV.clear(); bots._NAV.update(self.saved[1])
        bots._STATE["bots"].clear(); bots._STATE["bots"].update(self.saved[2])

    def test_due_halfway_with_the_setting_only(self):
        real = login_flow.match_settings
        with mock.patch.object(login_flow, "match_settings", lambda: dict(real(), cyborg_supply_drop=True)):
            self.assertFalse(login_flow._cyborg_supply_due(100.0 + 134.0))
            self.assertTrue(login_flow._cyborg_supply_due(100.0 + 135.0))
            cyborg.S["supply"] = True
            self.assertFalse(login_flow._cyborg_supply_due(100.0 + 200.0))
        cyborg.S["supply"] = False
        with mock.patch.object(login_flow, "match_settings", lambda: dict(real(), cyborg_supply_drop=False)):
            self.assertFalse(login_flow._cyborg_supply_due(100.0 + 200.0))

    def test_the_pile_lands_near_the_humans_away_from_the_cyborgs(self):
        for seed in range(20):
            spot = login_flow._cyborg_supply_spot(self.humans, self.cyborgs, random.Random(seed))
            d_h = abs(spot[0] - 0.0)
            d_c = abs(spot[0] + 3000.0)
            self.assertTrue(1500 <= d_h <= 4500, spot)
            self.assertGreaterEqual(d_c, 2000)

    def test_drop_goods_and_lines(self):
        login_flow._cyborg_supply(self.humans, self.cyborgs, random.Random(3))
        self.assertTrue(cyborg.S["supply"])
        guns = [m for m in self.sent if m[:2] == b"\xb1\x00"]
        items = [m for m in self.sent if m[:2] == b"\xb1\x06"]
        self.assertEqual(len(guns), 2)
        self.assertEqual(sorted(struct.unpack_from("<H", m, 2)[0] for m in items), [5018, 5233, 5233, 7016, 7016])
        to_human = [m for p, msgs in self.pushed if p is self.human for m in msgs]
        to_borg = [m for p, msgs in self.pushed if p is self.borg for m in msgs]
        self.assertEqual(len(to_human), 1)
        self.assertIn("m from you".encode("utf-16-le"), to_human[0])
        self.assertIn("for the humans".encode("utf-16-le"), to_borg[0])

    def test_no_living_human_no_drop(self):
        bots._PLAYERS[0x2401]["dead"] = True
        login_flow._cyborg_supply(self.humans, self.cyborgs, random.Random(1))
        self.assertEqual(self.sent, [])


if __name__ == "__main__":
    unittest.main()
