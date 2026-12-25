# SPDX-License-Identifier: AGPL-3.0-only
"""sightline_dev/item_table.json and its maker, tools/make_item_table.py (Dec 23): the item types and base indexes that get a
level entry at login, from the game's own item list and the rule of the game's program (types 0 to 10, by base index)."""
import io
import json
import os
import struct
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

from sightline_dev import login_flow as lf  # noqa: E402
import make_item_table as mit  # noqa: E402

LIST = b"""<?xml version="1.0" encoding="UTF-8"?>
<item_list>
 <item><index>101</index><itemtype>0</itemtype><baseindex>7</baseindex></item>
 <item><index>201</index><itemtype>0</itemtype><baseindex>7</baseindex></item>
 <item><index>102</index><itemtype>0</itemtype><baseindex>3</baseindex></item>
 <item><index>5</index><itemtype>1</itemtype><baseindex>0</baseindex></item>
 <item><index>8001</index><itemtype>10</itemtype><baseindex>0</baseindex></item>
 <item><index>9003</index><itemtype>11</itemtype><baseindex>0</baseindex></item>
 <item><index>9</index><itemtype>4</itemtype></item>
 <!-- <item><index>1</index><itemtype>0</itemtype><baseindex>99</baseindex></item> -->
</item_list>
"""


class Maker(unittest.TestCase):
    def test_each_base_once_and_only_the_eleven_types(self):
        self.assertEqual(mit.bases_by_type(LIST), {"0": [3, 7], "1": [0], "10": [0]})

    def test_another_list_is_refused(self):
        with tempfile.TemporaryDirectory() as d:
            src, out = os.path.join(d, "item_list.xml"), os.path.join(d, "out.json")
            Path(src).write_bytes(LIST)
            with redirect_stdout(io.StringIO()):
                self.assertEqual(mit.main(["x", src, out]), 1)
            self.assertFalse(os.path.exists(out))
            doc = mit.table(LIST)
            with mock.patch.object(mit, "GAME_SHA256", doc["sha256"]), redirect_stdout(io.StringIO()):
                self.assertEqual(mit.main(["x", src, out]), 0)
            self.assertEqual(json.loads(Path(out).read_text()), doc)


class Table(unittest.TestCase):
    def setUp(self):
        self.doc = json.loads((ROOT / "sightline_dev" / "item_table.json").read_text(encoding="utf-8"))

    def test_from_the_games_own_list(self):
        self.assertEqual(self.doc["sha256"], mit.GAME_SHA256)
        self.assertLessEqual({int(t) for t in self.doc["bases_by_type"]}, set(range(mit.TYPES)))
        for bases in self.doc["bases_by_type"].values():
            self.assertEqual(bases, sorted(set(bases)))
            self.assertLess(bases[-1], 1 << 16)                      # u16 in the message

    def test_every_item_the_server_gives_has_its_entry(self):
        """an item of these types without one closes the game (but the released guns the game's list never had: 13, 153)"""
        slots = json.loads((ROOT / "sightline_dev" / "unlock_slots.json").read_text())["slots"]
        have = set(lf._level_nodes())
        lacking = {(s[0], s[3]) for s in slots if len(s) == 4 and s[0] < mit.TYPES} - have
        self.assertLessEqual(lacking, {(0, 13), (0, 153)})

    def test_the_guns_of_the_official_recordings(self):
        seen = (18, 20, 21, 29, 30, 34, 62, 69, 110, 112, 150, 181, 184, 190, 193, 194, 213)
        self.assertLessEqual({(lf.WEAPON_TYPE, b) for b in seen}, set(lf._level_nodes()))

    def test_the_message_holds_each_once(self):
        with mock.patch.object(lf, "match_settings", lambda: {}):
            got = [struct.unpack_from("<BHih", f, o) for f in lf.item_stats() for o in range(1, len(f), 9)]
        self.assertEqual([(t, b) for t, b, _x, _l in got], lf._level_nodes())
        self.assertEqual(len(got), len({(t, b) for t, b, _x, _l in got}))
        self.assertEqual({(x, lv) for _t, _b, x, lv in got}, {(0, 100)})

    def test_after_a_match_only_the_guns(self):
        with mock.patch.object(lf, "match_settings", lambda: {}):
            kinds = {struct.unpack_from("<B", f, o)[0] for f in lf.item_stats(types=(lf.WEAPON_TYPE,))
                     for o in range(1, len(f), 9)}
        self.assertEqual(kinds, {lf.WEAPON_TYPE})


if __name__ == "__main__":
    unittest.main()
