# SPDX-License-Identifier: AGPL-3.0-only
"""Wallbangs: does a bullet's line go through the map?

The kill feed's wallbang icon is KillPlayer flag 0x4 (Nov 10, found with
a player). The shooter's game says nothing about it (8,686 official kills, every
byte of their hit reports checked): the official server decided it from the
map. The line it used is the bullet's own, the shooter's eyes to the spot
hit, as the shooter's HitInfo C 90 gives it (origin, direction, distance):
against 25,910 official kill lines and the level's own meshes that line
finds 42% of the wallbangs with 1 icon in 2 right, where any line between
the two characters' bodies puts the icon on 8-22% of all kills.

map_walls/<name>.bin (tools/wall_mesh.py): the map's level triangles, in
cm from a corner, and per 4 m column of the map the triangles reaching into
it. crosses walks the columns along the line and tests their triangles.
Pure Python (the servers have no numpy): a kill line crosses a few dozen
columns of a few hundred triangles, a few ms.

Moving parts (Dec 18): the mesh is the static level
only, so a bullet through Tower's turning centre, Cruise's bar, Ironwork's
press or doors, Oceanfront's gates and ship, Dam's lifts or a train counted
as clear. The bots' eyes already have them as they stand now
(hazards.blockers: boxes, and small sight grids per state, each checked
against the official hit lines when it was made). movers_cross tests a
line against that list; login_flow passes it in when "wall_movers" is on
(default off).
"""
from __future__ import annotations

import array
import itertools
import math
import os
import struct
import threading
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
WALLS_DIR = os.path.join(HERE, "map_walls")
MAGIC = b"WLL2"
SKIP_FROM = 30.0       # cm of the line at the shooter's end left out (what they lean on)
SKIP_TO = 20.0         # and at the target's (their own body's surroundings)

_lock = threading.Lock()
_loaded: dict = {}


class Walls:
    def __init__(self, data: bytes):
        if data[:4] != MAGIC:
            raise ValueError("not a wall mesh")
        ox, oy, oz, cell, nx, nz, nv, nt = struct.unpack_from("<3ffIIII", data, 4)
        body = zlib.decompress(data[4 + struct.calcsize("<3ffIIII"):])
        self.o = (ox, oy, oz)
        self.cell, self.nx, self.nz = cell, nx, nz
        swap = struct.pack("<H", 1)[0] != 1          # big-endian host: the file is little-endian

        def ints(code, start, count):
            out = array.array(code)
            out.frombytes(body[start:start + count * 4])
            if swap:
                out.byteswap()
            return out

        def undelta(d):
            return array.array("i", itertools.accumulate(d))
        o = 0
        vd = undelta(ints("i", o, nv * 3))          # column by column: x..., y..., z...
        o += nv * 12
        v = array.array("i", bytes(12 * nv))
        v[0::3], v[1::3], v[2::3] = vd[:nv], vd[nv:2 * nv], vd[2 * nv:]
        t = undelta(ints("i", o, nt * 3))
        o += nt * 12
        self.flags = body[o:o + nt]
        o += nt
        s = ints("I", o, nx * nz + 1)
        o += (nx * nz + 1) * 4
        ld = ints("i", o, (len(body) - o) // 4)
        lst = array.array("i", bytes(4 * len(ld)))
        for a, b in itertools.pairwise(s):
            if a < b:
                lst[a:b] = array.array("i", itertools.accumulate(ld[a:b]))
        self.v, self.t, self.starts, self.list = v, t, s, lst
        self.nt = nt

    def _cells(self, ax, az, bx, bz):
        """Column indexes the segment (in cm from the corner) passes through."""
        c = self.cell
        x, z = ax / c, az / c
        ex, ez = bx / c, bz / c
        ix, iz = int(math.floor(x)), int(math.floor(z))
        jx, jz = int(math.floor(ex)), int(math.floor(ez))
        dx, dz = ex - x, ez - z
        sx = 1 if dx > 0 else -1
        sz = 1 if dz > 0 else -1
        tdx = abs(1.0 / dx) if dx else math.inf
        tdz = abs(1.0 / dz) if dz else math.inf
        tmx = ((ix + (sx > 0)) - x) / dx if dx else math.inf
        tmz = ((iz + (sz > 0)) - z) / dz if dz else math.inf
        out = []
        for _ in range(self.nx + self.nz + 2):
            if 0 <= ix < self.nx and 0 <= iz < self.nz:
                out.append(ix * self.nz + iz)
            if ix == jx and iz == jz:
                break
            if tmx < tmz:
                tmx += tdx
                ix += sx
            else:
                tmz += tdz
                iz += sz
        return out

    def crosses(self, a, b, skip_a: float = SKIP_FROM, skip_b: float = SKIP_TO, wire: bool = True) -> bool:
        """True when the segment a -> b (world cm), less its first skip_a and
        last skip_b cm, passes through a triangle of the map."""
        ox, oy, oz = self.o
        dx, dy, dz = b[0] - a[0], b[1] - a[1], b[2] - a[2]
        length = math.sqrt(dx * dx + dy * dy + dz * dz)
        if length <= skip_a + skip_b:
            return False
        ux, uy, uz = dx / length, dy / length, dz / length
        sx, sy, sz = a[0] - ox + ux * skip_a, a[1] - oy + uy * skip_a, a[2] - oz + uz * skip_a
        L = length - skip_a - skip_b
        ex, ey, ez = sx + ux * L, sy + uy * L, sz + uz * L
        ylo, yhi = min(sy, ey) - 1.0, max(sy, ey) + 1.0
        v, t, flags, starts, lst = self.v, self.t, self.flags, self.starts, self.list
        seen = set()
        for c in self._cells(sx, sz, ex, ez):
            for k in range(starts[c], starts[c + 1]):
                i = lst[k]
                if i in seen:
                    continue
                seen.add(i)
                if not wire and flags[i]:
                    continue
                i3 = 3 * i
                p0, p1, p2 = 3 * t[i3], 3 * t[i3 + 1], 3 * t[i3 + 2]
                y0, y1, y2 = v[p0 + 1], v[p1 + 1], v[p2 + 1]
                if max(y0, y1, y2) < ylo or min(y0, y1, y2) > yhi:
                    continue
                x0, z0 = v[p0], v[p0 + 2]
                e1x, e1y, e1z = v[p1] - x0, y1 - y0, v[p1 + 2] - z0
                e2x, e2y, e2z = v[p2] - x0, y2 - y0, v[p2 + 2] - z0
                px, py, pz = uy * e2z - uz * e2y, uz * e2x - ux * e2z, ux * e2y - uy * e2x
                det = e1x * px + e1y * py + e1z * pz
                if -1e-9 < det < 1e-9:
                    continue
                inv = 1.0 / det
                tx, ty, tz = sx - x0, sy - y0, sz - z0
                bu = (tx * px + ty * py + tz * pz) * inv
                if bu < 0.0 or bu > 1.0:
                    continue
                qx, qy, qz = ty * e1z - tz * e1y, tz * e1x - tx * e1z, tx * e1y - ty * e1x
                bv = (ux * qx + uy * qy + uz * qz) * inv
                if bv < 0.0 or bu + bv > 1.0:
                    continue
                d = (e2x * qx + e2y * qy + e2z * qz) * inv
                if 0.0 < d < L:
                    return True
        return False


def _hits_box(a, b, box) -> bool:
    """Does the segment a-b pass through the box (xmin, xmax, ymin, ymax, zmin, zmax)? (hazards.segment_hits_box)"""
    t0, t1 = 0.0, 1.0
    for k in range(3):
        lo, hi = box[2 * k], box[2 * k + 1]
        d = b[k] - a[k]
        if abs(d) < 1e-9:
            if a[k] < lo or a[k] > hi:
                return False
            continue
        u, v = (lo - a[k]) / d, (hi - a[k]) / d
        if u > v:
            u, v = v, u
        t0, t1 = max(t0, u), min(t1, v)
        if t0 > t1:
            return False
    return True


def movers_cross(movers, a, b, skip_a: float = SKIP_FROM, skip_b: float = SKIP_TO) -> bool:
    """True when the segment a -> b, less its first skip_a and last skip_b cm, passes through one of the map's
    moving parts as they stand now (hazards.blockers: boxes, or small sight grids with clear())."""
    if not movers:
        return False
    dx, dy, dz = b[0] - a[0], b[1] - a[1], b[2] - a[2]
    length = math.sqrt(dx * dx + dy * dy + dz * dz)
    if length <= skip_a + skip_b:
        return False
    ux, uy, uz = dx / length, dy / length, dz / length
    s = (a[0] + ux * skip_a, a[1] + uy * skip_a, a[2] + uz * skip_a)
    e = (b[0] - ux * skip_b, b[1] - uy * skip_b, b[2] - uz * skip_b)
    for m in movers:
        try:
            if hasattr(m, "clear"):
                if not m.clear(s, e, 0.0, 0.0):
                    return True
            elif _hits_box(s, e, m):
                return True
        except Exception:
            continue
    return False


def walls_for(name) -> Walls | None:
    """The map's wall mesh (loaded once, then kept), or None without one."""
    if not name:
        return None
    name = os.path.basename(str(name))
    with _lock:
        if name in _loaded:
            return _loaded[name]
        try:
            with open(os.path.join(WALLS_DIR, name + ".bin"), "rb") as fh:
                w = Walls(fh.read())
        except (OSError, ValueError, zlib.error, struct.error):
            w = None
        _loaded[name] = w
        return w


def hit_line(hit: bytes):
    """(eyes, spot hit) of a HitInfo C 90 (origin f32 x3 at 11, direction at
    23, distance at 49), or None."""
    if len(hit) < 53:
        return None
    o = struct.unpack_from("<3f", hit, 11)
    u = struct.unpack_from("<3f", hit, 23)
    d = struct.unpack_from("<f", hit, 49)[0]
    n = math.sqrt(u[0] * u[0] + u[1] * u[1] + u[2] * u[2])
    if not all(map(math.isfinite, o + u + (d,))) or n < 1e-6 or not 0.0 < d < 100000.0:
        return None
    return o, (o[0] + u[0] / n * d, o[1] + u[1] / n * d, o[2] + u[2] / n * d)


def wallbang(name, hit: bytes, movers=None) -> bool:
    """Did the bullet of this hit report go through the map (and, given movers, its moving parts as they are)?"""
    w = walls_for(name)
    line = hit_line(hit)
    if w is None or line is None:
        return False
    try:
        return w.crosses(*line) or movers_cross(movers, *line)
    except Exception:
        return False
