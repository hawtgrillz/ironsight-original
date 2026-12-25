# SPDX-License-Identifier: AGPL-3.0-only
"""Battle Royale's Drop Bots (Dec 23): six a round for the team mode, four for solo, standing in the map's two zones; broken,
one leaves a drone item; bots leave them alone; gone with the round. Match setting "br_drop_bots"."""
import os
import random
import struct
import sys
import time
import unittest
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.dirname(__file__))

from sightline_dev import bots, login_flow as lf  # noqa: E402
from test_bot_ai import BotCase, make_bot  # noqa: E402

ZONES = {"boxes": {"sz_box_a": {"pos": [0, 0, 0], "half": [2000, 300, 2000]},
                   "sz_box_b": {"pos": [10000, 0, 0], "half": [2000, 300, 2000]}}}
NODES = [[x + z, 0.0, y] for z in (0, 10000) for x in range(-1800, 1801, 600) for y in range(-1800, 1801, 600)]


class DropBots(BotCase):
    def setUp(self):
        super().setUp()
        self.settings = {"br_drop_bots": True, "tbr_royale": True}
        self.info = ZONES
        self.sent = []
        bots._STATE["bots"] = {}
        def add_npc(prop, modifier, pos, hp, gun, team=0, name="", hold=False):
            ent = 0x6100 + len(bots._STATE["bots"])
            bots._STATE["bots"][ent] = dict(make_bot(ent, team, tuple(int(v) for v in pos)), hp=hp, npc=True)
            return ent, [b"\xaf" + struct.pack("<I", ent)]
        for p in (mock.patch.object(bots, "add_npc", add_npc),
                  mock.patch.object(lf, "_npc_costume", lambda ent, row: None),
                  mock.patch.object(bots, "npc_gone", lambda e: (bots._STATE["bots"].pop(e), [b"\xb0" + struct.pack("<I", e)])[1]),
                  mock.patch.object(lf, "match_settings", lambda: dict(self.settings)),
                  mock.patch.object(lf.brm, "map_info", lambda m: self.info),
                  mock.patch.object(lf, "_takeover_live", lambda: [SimpleNamespace(entity=1)]),
                  mock.patch.object(lf, "_push_tcp", lambda p, msgs: self.sent.extend(msgs)),
                  mock.patch.object(lf, "_broadcast", self.sent.extend),
                  mock.patch.object(lf, "_log_event", lambda ev, **kw: None)):
            p.start()
            self.addCleanup(p.stop)

    def boxes(self):
        return {e: b for e, b in bots._STATE["bots"].items() if b.get("drop_box")}

    def test_three_or_two_in_each_zone_apart(self):
        for mode, each in ((49, 3), (45, 2)):
            got = lf._dropbot_spots(mode, NODES, random.Random(5))
            self.assertEqual(len([p for p in got if p[0] < 5000]), each)
            self.assertEqual(len(got), 2 * each)
            for i, p in enumerate(got):
                for q in got[:i]:
                    self.assertGreaterEqual((p[0] - q[0]) ** 2 + (p[2] - q[2]) ** 2, lf.DROPBOT_APART_CM ** 2)

    def test_a_map_without_zones_uses_its_paths(self):
        self.info = {}
        self.assertEqual(len(lf._dropbot_spots(49, NODES, random.Random(5))), 6)
        self.assertEqual(lf._dropbot_spots(48, NODES, random.Random(5)), [])

    def test_they_come_in_and_leave_with_the_round(self):
        self.assertEqual(lf._dropbots_in(49, NODES, random.Random(5)), 6)
        self.assertEqual(len(self.boxes()), 6)
        self.assertTrue(all(b["statue"] and b["hp"] == lf.DROPBOT_HP for b in self.boxes().values()))
        self.assertEqual(sum(m[:1] == b"\xaf" for m in self.sent), 6)
        self.sent.clear()
        lf._dropbots_out()
        self.assertEqual(self.boxes(), {})
        self.assertEqual(sum(m[:1] == b"\xb0" for m in self.sent), 6)

    def test_broken_it_leaves_its_item(self):
        lf._dropbots_in(49, NODES, random.Random(5))
        ent, b = next(iter(self.boxes().items()))
        with mock.patch.object(lf, "_tbr_drop_item", lambda rng: 5501):
            out = lf._dropbot_death(ent, 7)
        self.assertEqual(out[0][:4], b"\xb1\x06" + struct.pack("<H", 5501))
        with mock.patch.object(lf, "_tbr_drop_item", lambda rng: None):
            self.assertEqual(lf._dropbot_death(ent, 7), [])
        bots._STATE["bots"][0x6001] = make_bot(0x6001, 0, (0, 0, 0))
        self.assertEqual(lf._dropbot_death(0x6001, 7), [])

    def test_bots_leave_them_alone(self):
        me, box = make_bot(0x6001, 0, (0, 0, 0)), make_bot(0x6002, 1, (300, 0, 0))
        bots._STATE["bots"] = {0x6001: me, 0x6002: box}
        with mock.patch.object(bots, "_sees", return_value=True), mock.patch.object(bots, "_protected", return_value=False):
            self.assertIsNotNone(bots._targets(me, time.monotonic(), 5000.0))
            box["drop_box"] = True
            self.assertIsNone(bots._targets(me, time.monotonic(), 5000.0))

    def test_off(self):
        self.settings.pop("br_drop_bots")
        self.assertFalse(lf._dropbots_on())


if __name__ == "__main__":
    unittest.main()
