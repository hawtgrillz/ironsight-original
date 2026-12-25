# SPDX-License-Identifier: AGPL-3.0-only
"""tools/bsn.py: level scene files read and written back byte for byte."""
import glob
import os
import struct
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools"))
import bsn  # noqa: E402
import objkeys  # noqa: E402


def node(kind, name, pos, body):
    base = struct.pack("<I", 4) + objkeys.key(name) + struct.pack("<9f", *pos, 0, 90, 0, 1, 1, 1) + b"\x01"
    return struct.pack("<I", kind) + base + body


def scene(nodes, physics=()):
    out = [b"LEVL", struct.pack("<II", 0x4C, len(nodes))] + list(nodes) + [struct.pack("<I", 0)]
    out += [struct.pack("<I", 0), struct.pack("<I", len(physics))] + list(physics)
    out += [struct.pack("<I", 0)] * 4
    out += [bsn.pack_str("map\\pvp\\test\\test\\#ai.nm"), struct.pack("<I", 0)]
    return b"".join(out)


SPAWN = node(7, "spawn1", (100, 0, -50), struct.pack("<II", 2, 1))
OBSTACLE = node(9, "obstacle1", (0, 10, 0), struct.pack("<I", 3) + bytes(12) + struct.pack("<f", 1) + b"\0\0" + bytes(24))


class Synthetic(unittest.TestCase):
    def test_reads_and_writes_back(self):
        box = bsn.physics_item((1, 2, 3), (0, 0, 0, 1), (2, 2, 2), "engine\\primitive\\primitive_box.phs")
        d = scene([SPAWN, OBSTACLE], [box])
        lv = bsn.Level(d)
        self.assertEqual([n.type for n in lv.nodes], [7, 9])
        self.assertEqual(objkeys.name_of(lv.nodes[0].key), "spawn1")
        self.assertEqual(lv.nodes[0].pos, (100.0, 0.0, -50.0))
        self.assertEqual(lv.lists["physics"], [box])
        self.assertEqual(lv.to_bytes(), d)

    def test_edits_land_in_place(self):
        lv = bsn.Level(scene([SPAWN]))
        lv.nodes[0].pos = (5.0, 6.0, 7.0)
        lv.nodes.append(bsn.Node(OBSTACLE))
        again = bsn.Level(lv.to_bytes())
        self.assertEqual(again.nodes[0].pos, (5.0, 6.0, 7.0))
        self.assertEqual(len(again.nodes), 2)

    def test_a_short_file_is_refused(self):
        with self.assertRaises(bsn.Err):
            bsn.Level(scene([SPAWN])[:-3])


# a few of the 23 (all of them take ~30 s): the stubs, the smallest and one with every big list
STAGED = sorted(p for p in glob.glob("scratch/weather/x/map/pvp/*/*.bsn")
                if os.path.basename(p) in ("riverside.bsn", "apartment.bsn", "tower.bsn"))


@unittest.skipUnless(STAGED, "the game's level files aren't staged here")
class GameMaps(unittest.TestCase):
    def test_every_map_writes_back_identical(self):
        for p in STAGED:
            d = open(p, "rb").read()
            self.assertEqual(bsn.Level(d).to_bytes(), d, p)


if __name__ == "__main__":
    unittest.main()
