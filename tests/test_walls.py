# SPDX-License-Identifier: AGPL-3.0-only
"""The wallbang icon: KillPlayer flag 0x4 on a bullet kill whose
line, the shooter's eyes to the spot hit, goes through the map (walls.py,
map_walls/<name>.bin from tools/wall_mesh.py)."""
import math
import os
import struct
import sys
import unittest
import zlib
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import bots, walls  # noqa: E402


def mesh(tris, origin=(0.0, 0.0, 0.0), cell=400.0, nx=4, nz=4, flags=None):
    """A wall mesh file of these triangles (cm from origin, whole numbers)."""
    verts, idx = [], []
    for t in tris:
        for p in t:
            idx.append(len(verts))
            verts.append(p)
    nt = len(tris)
    cells = [[] for _ in range(nx * nz)]
    for i, t in enumerate(tris):
        xs = [p[0] for p in t]
        zs = [p[2] for p in t]
        for cx in range(max(0, int(min(xs) // cell)), min(nx - 1, int(max(xs) // cell)) + 1):
            for cz in range(max(0, int(min(zs) // cell)), min(nz - 1, int(max(zs) // cell)) + 1):
                cells[cx * nz + cz].append(i)
    starts, flat = [], []
    for c in cells:
        starts.append(len(flat))
        prev = 0
        for i in c:                       # each column's list as deltas
            flat.append(i - prev)
            prev = i
    starts.append(len(flat))

    def deltas(seq):
        out, prev = [], 0
        for x in seq:
            out.append(x - prev)
            prev = x
        return out
    cols = [p[0] for p in verts] + [p[1] for p in verts] + [p[2] for p in verts]
    body = (struct.pack("<%di" % len(cols), *deltas(cols)) + struct.pack("<%di" % len(idx), *deltas(idx))
            + bytes(flags or [0] * nt) + struct.pack("<%dI" % len(starts), *starts)
            + struct.pack("<%di" % len(flat), *flat))
    return walls.MAGIC + struct.pack("<3ffIIII", *origin, cell, nx, nz, len(verts), nt) + zlib.compress(body)


# a wall at x = 800 (cm from the origin), 0-300 high, z 0-1200: two triangles
WALL = [((800, 0, 0), (800, 300, 0), (800, 0, 1200)), ((800, 300, 0), (800, 300, 1200), (800, 0, 1200))]


def hit_report(o, to):
    d = math.dist(o, to)
    u = [(to[i] - o[i]) / d for i in range(3)]
    return b"\x90" + struct.pack("<IIH", 0x30, 0x20, 3) + struct.pack("<3f", *o) + struct.pack("<3f", *u) \
        + bytes(14) + struct.pack("<f", d) + bytes(13)


class Walls(unittest.TestCase):
    def setUp(self):
        self.w = walls.Walls(mesh(WALL, origin=(-1000.0, -100.0, -1000.0)))

    def test_through_the_wall_and_beside_it(self):
        # world = mesh + origin: the wall at x = -200, y -100..200, z -1000..200
        self.assertTrue(self.w.crosses((-600, 50, -400), (300, 60, -300)))
        self.assertFalse(self.w.crosses((-600, 50, -400), (-250, 60, -300)))     # stops short of it
        self.assertFalse(self.w.crosses((-600, 50, 600), (300, 60, 600)))        # past its end (z 200)
        self.assertFalse(self.w.crosses((-600, 300, -400), (300, 320, -300)))    # over its top
        # the last 20 cm (around the target) don't count: a target right behind the wall
        self.assertFalse(self.w.crosses((-600, 50, -400), (-190, 50, -400)))

    def test_hit_report_line(self):
        o, to = (-600.0, 50.0, -400.0), (300.0, 60.0, -300.0)
        line = walls.hit_line(hit_report(o, to))
        self.assertTrue(all(abs(a - b) < 0.01 for a, b in zip(line[1], to)))
        self.assertIsNone(walls.hit_line(b"\x90" + bytes(20)))

    def test_the_kill_flag(self):
        hit = hit_report((-600.0, 50.0, -400.0), (300.0, 60.0, -300.0))
        with mock.patch.dict(bots._STATE, {"wallbang_hook": lambda h: self.w.crosses(*walls.hit_line(h)),
                                           "kill_flags_extra": 0, "kill_flags_test": 0}):
            bots.set_kill_hit(hit)
            try:
                rifle = next(g for g, v in bots.GUNS.items() if str(v.get("type")) == "bullet_ar")
                self.assertEqual(bots.kill_flags(rifle) & bots.KILL_FLAG_WALLBANG, bots.KILL_FLAG_WALLBANG)
                knife = next(g for g, v in bots.GUNS.items() if v.get("type") == "melee")
                self.assertEqual(bots.kill_flags(knife) & bots.KILL_FLAG_WALLBANG, 0)
            finally:
                bots.set_kill_hit(None)
            self.assertEqual(bots.kill_flags(rifle) & bots.KILL_FLAG_WALLBANG, 0)    # no hit held: none


if __name__ == "__main__":
    unittest.main()
