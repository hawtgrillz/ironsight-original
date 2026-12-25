# SPDX-License-Identifier: AGPL-3.0-only
"""A part taken off a gun stays off (Nov 14): RemoveEquipItem 57 for an
attachment (item type 1, no gun in it) drops the saved part, not only the
game's own view of it."""

import os
import struct
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.dirname(__file__))

from sightline_dev import login_flow as lf  # noqa: E402
from test_loadout_items import attach, equip, items, parts_of_kinds  # noqa: E402


class S:
    account_id = 4519
    launch_id = b"r" * 8


def remove(uid, lo, slot, itype=lf.ATTACHMENT_TYPE):
    return b"\x57" + bytes([itype]) + struct.pack("<QBB", uid, lo, slot)


def saved_parts(lo):
    mine = lf._load_json_cached(lf.EQUIP_PATH, {}).get(str(S.account_id), {}) if os.path.exists(lf.EQUIP_PATH) else {}
    out = {}
    for k, v in mine.items():
        if k.startswith(f"att:{lo}:"):
            f = bytes.fromhex(v)
            out[(struct.unpack_from("<Q", f, 1)[0], int(k.rsplit(":", 1)[1]))] = struct.unpack_from("<Q", f, 10)[0]
    return out


def two_primaries():
    return [u for u in items(0, 80) if lf._item_info(u)[1] == 0 and u not in lf.DEFAULT_WEAPONS][:2]


class PartRemoval(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.saved = lf.EQUIP_PATH, lf.match_settings
        lf.EQUIP_PATH = os.path.join(self.tmp.name, "equips.json")
        lf._last_part_gun.clear()

    def tearDown(self):
        lf.EQUIP_PATH, lf.match_settings = self.saved
        lf._last_part_gun.clear()
        self.tmp.cleanup()

    def fit(self, gun, parts, lo=0):
        lf.equip_item(S(), equip(gun, lo))
        for i, a in enumerate(parts):
            lf.equip_item(S(), attach(a, lo, i, gun))

    def test_the_part_taken_off_is_gone(self):
        gun = two_primaries()[0]
        a, b = parts_of_kinds(2)
        self.fit(gun, [a, b])
        self.assertEqual(sorted(saved_parts(0).values()), sorted([a, b]))
        out = lf.remove_equip(S(), remove(b, 0, 1))
        self.assertEqual(out, [b"\x57" + struct.pack("<QB", b, 1)])
        self.assertEqual(list(saved_parts(0).values()), [a])
        self.assertNotIn(b, [struct.unpack_from("<QBQ", f, 1)[2] for f in lf.saved_equips(S.account_id) if f[0] == 0x56])

    def test_only_that_loadout(self):
        gun = two_primaries()[0]
        a, = parts_of_kinds(1)
        self.fit(gun, [a], lo=0)
        self.fit(gun, [a], lo=1)
        lf.remove_equip(S(), remove(a, 1, 0))
        self.assertEqual(list(saved_parts(0).values()), [a])
        self.assertEqual(saved_parts(1), {})

    def test_two_guns_with_it_the_one_last_fitted(self):
        g1, g2 = two_primaries()
        a, = parts_of_kinds(1)
        self.fit(g1, [a], lo=2)
        lf.equip_item(S(), equip(g2, 2, 1))
        lf.equip_item(S(), attach(a, 2, 0, g2))
        lf.equip_item(S(), attach(a, 2, 0, g1))       # back on the first gun's screen
        both = saved_parts(2)
        if len(both) < 2:
            self.skipTest("one part goes on one gun only here")
        lf.remove_equip(S(), remove(a, 2, 0))
        self.assertEqual(saved_parts(2), {(g2, 0): a})

    def test_off_keeps_it(self):
        settings = self.saved[1]
        lf.match_settings = lambda: dict(settings(), remove_parts=False)
        gun = two_primaries()[0]
        a, = parts_of_kinds(1)
        self.fit(gun, [a])
        lf.remove_equip(S(), remove(a, 0, 0))
        self.assertEqual(list(saved_parts(0).values()), [a])

    def test_helper_narrows_by_slot(self):
        mine = {"att:0:a:0": lf._attach_reply(0xA, 0, 7).hex(), "att:0:b:3": lf._attach_reply(0xB, 3, 7).hex(),
                "att:1:a:0": lf._attach_reply(0xA, 0, 7).hex()}
        self.assertEqual(lf._attachment_removals(mine, 0, 3, 7), ["att:0:b:3"])
        self.assertEqual(sorted(lf._attachment_removals(mine, 0, 0xFF, 7)), ["att:0:a:0", "att:0:b:3"])
        self.assertEqual(lf._attachment_removals(mine, 0, 0xFF, 7, last_gun=0xA), ["att:0:a:0"])
        self.assertEqual(lf._attachment_removals(mine, 0, 3, 8), [])


if __name__ == "__main__":
    unittest.main()
