# SPDX-License-Identifier: AGPL-3.0-only
"""Nov 29: Mission NPCs leave their wave row's drop (drop_pattern.xml: an ammo box
item by its chance, lying where the NPC fell)."""
import os
import struct
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import bots, login_flow as lf, mission  # noqa: E402


class Pick:
    def __init__(self, item):
        self.item = item

    def choices(self, items, weights):
        return [self.item if self.item in items else items[-1]]


class MissionDrops(unittest.TestCase):
    def setUp(self):
        drops, items = dict(bots._DROPS), dict(bots._DROP_ITEMS)
        self.addCleanup(lambda: (bots._DROPS.clear(), bots._DROPS.update(drops),
                                 bots._DROP_ITEMS.clear(), bots._DROP_ITEMS.update(items)))
        self.run_ = mission.Run(29, 0.0)
        self.row = next(i for i, r in enumerate(self.run_.rows) if r.get("drop") == "ammo_box_def_90")

    def drop(self, item, settings=None):
        with mock.patch.object(bots, "_drop_pos", lambda v: [100.0, 0.0, 200.0]), \
                mock.patch.object(lf, "match_settings", lambda: settings or {}):
            return lf._mission_drop(self.run_, self.row, 0x700, rng=Pick(item))

    def test_an_ammo_box_where_it_fell(self):
        out = self.drop(7013)
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0][:2], b"\xb1\x06")
        self.assertEqual(struct.unpack_from("<H", out[0], 2)[0], 7013)
        obj = struct.unpack_from("<I", out[0], 14)[0]
        self.assertEqual(bots.drop_item_of(obj), 7013)
        self.assertIn(7013, lf.MAGAZINE_ITEMS)

    def test_its_chance_of_nothing(self):
        self.assertEqual(self.drop(0), [])

    def test_off(self):
        self.assertEqual(self.drop(7013, {"mission_drops": False}), [])

    def test_weapon_rows_drop_nothing_more(self):
        row = next(i for i, r in enumerate(self.run_.rows) if r.get("drop") == "weapon")
        with mock.patch.object(lf, "match_settings", lambda: {}):
            self.assertEqual(lf._mission_drop(self.run_, row, 0x700, rng=Pick(7013)), [])


if __name__ == "__main__":
    unittest.main()
