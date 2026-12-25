# SPDX-License-Identifier: AGPL-3.0-only
"""!item (Nov 21): the test server only, the game's own field items laid in front of the one
who typed it; a trinitium in a running Takeover is a real one."""

from pathlib import Path
import math
import struct
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import login_flow as lf  # noqa: E402
from sightline_dev import takeover  # noqa: E402
from sightline_dev import field_items  # noqa: E402


class P:
    account_id = 78
    entity = 0x3302
    launch_id = b"LAUNCH02"


def _item_pos(msg: bytes):
    """item index and position of a b1 06 field object (bots.place_item's layout)"""
    item = struct.unpack_from("<H", msg, 2)[0]
    obj = struct.unpack_from("<I", msg, 14)[0]
    pos = struct.unpack_from("<3h", msg, 18)
    return item, obj, pos


class ItemCommand(unittest.TestCase):
    def setUp(self):
        for name in ("match_settings", "_player_of", "_broadcast", "_log_event", "_server_line", "_router"):
            self.addCleanup(setattr, lf, name, getattr(lf, name))
        self.settings = {"item_command": True}
        lf.match_settings = lambda: dict(self.settings)
        lf._player_of = lambda s: P()
        self.sent, self.logs = [], []
        lf._broadcast = lambda msgs: self.sent.extend(msgs)
        lf._log_event = lambda ev, **kw: self.logs.append((ev, kw))
        lf._server_line = lambda text: text
        lf._router = lambda: None
        saved_p = lf.bots._PLAYERS.get(P.entity)
        self.addCleanup(lambda: lf.bots._PLAYERS.__setitem__(P.entity, saved_p) if saved_p is not None
                        else lf.bots._PLAYERS.pop(P.entity, None))
        lf.bots._PLAYERS[P.entity] = {"pos": [1000.0, 50.0, -2000.0], "yaw": 0}
        saved_s = dict(takeover.S)
        self.addCleanup(lambda: (takeover.S.clear(), takeover.S.update(saved_s)))
        takeover.S["on"] = False
        lf._round_clock[P.launch_id] = 0.0
        self.addCleanup(lf._round_clock.pop, P.launch_id, None)
        lf._finished.discard(P.launch_id)
        lf._item_last.clear()

    def test_one_item_in_front(self):
        out = lf.item_lines(None, "/item 5012")
        self.assertEqual(len(self.sent), 1)
        item, obj, pos = _item_pos(self.sent[0])
        self.assertEqual(item, 5012)
        # yaw 0: the player looks along +z (bots.debug_bring), 1.5 m ahead, 10 cm up
        self.assertEqual(pos, (1000, 60, -2000 + int(lf.ITEM_AHEAD_CM)))
        self.assertEqual(lf.bots.drop_item_of(obj), 5012)          # picked up as any placed item
        self.assertIn("EMP GRENADE", out[0])
        self.assertEqual(self.logs[-1], ("item_command", {"account": 78, "item": 5012, "n": 1}))

    def test_several_in_a_ring_capped(self):
        lf.item_lines(None, "/item 7004 50")
        self.assertEqual(len(self.sent), lf.ITEM_MAX)
        centre = (1000, -2000 + lf.ITEM_AHEAD_CM)
        for msg in self.sent:
            _i, _o, pos = _item_pos(msg)
            self.assertAlmostEqual(math.hypot(pos[0] - centre[0], pos[2] - centre[1]), 60.0, delta=2.0)

    def test_gap_unknown_ids_and_off(self):
        lf.item_lines(None, "/item 5001")
        self.assertIn("every", lf.item_lines(None, "/item 5001")[0])
        self.assertEqual(len(self.sent), 1)
        self.assertIn("No field item", lf.item_lines(None, "/item 1")[0])
        self.assertIn("!item <id>", lf.item_lines(None, "/item five")[0])
        self.settings["item_command"] = False
        self.assertIn("test server", lf.item_lines(None, "/item 5001")[0])

    def test_not_started(self):
        lf._round_clock.pop(P.launch_id, None)
        self.assertIn("started", lf.item_lines(None, "/item 5001")[0])
        self.assertEqual(self.sent, [])

    def test_trinitium_in_takeover_is_a_real_one(self):
        takeover.S["on"] = True
        takeover.S["drops"] = {}
        self.assertTrue(takeover.active())
        lf.item_lines(None, "/item %d 2" % takeover.ITEM)
        self.assertEqual(len(self.sent), 2)
        objs = [_item_pos(m)[1] for m in self.sent]
        self.assertEqual(set(takeover.S["drops"]), set(objs))      # scores when touched, goes after its time
        self.assertIsNone(lf.bots.drop_item_of(objs[0]))

    def test_list_lines_stay_short_and_cover_every_item(self):
        out = lf.item_lines(None, "/item list")
        self.assertTrue(all(len(line) < 127 for line in out))
        text = " ".join(out)
        for gr in ("sights", "grenades", "drones", "ammo", "trinitium", "event"):
            self.assertIn(gr, text)
        listed = 0
        for line in field_items.list_lines():
            for part in line.split(": ", 1)[1].split(", "):
                a, _s, b = part.partition("-")
                listed += (int(b) - int(a) + 1) if b else 1
        self.assertEqual(listed, len(field_items.FIELD_ITEMS))


if __name__ == "__main__":
    unittest.main()
