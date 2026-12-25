# SPDX-License-Identifier: AGPL-3.0-only
"""Line of sight through the map's own 3D geometry.

Every map's static level (the "#opt*.msh" meshes in map_<name>.wpg, in world
centimetres) is voxelised at 12.5 cm into a bit grid by tools/sightgrid.py
and kept here as map_sight/<name>.bin. A sight line is clear when no solid
voxel lies on it; the voxels are walked in order (Amanatides-Woo), skipping
whole 1 m blocks that hold nothing.

Checked against the official servers' recordings on Tower: 93% of the lines
from a shooter's eyes to the spot their bullet hit another player are clear
(the rest are shots through railings, windows and thin cover), and the
walls are where missed bullets stopped. The old 2D navmesh grid could not
tell floors apart or see over a crate.

File: b"SGT1", u32 header length, JSON header {org, size, vox, block}, then
lzma: the fine bits (numpy packbits order: voxel (ix, iy, iz) is bit
(ix * sy + iy) * sz + iz, most significant bit first), then the block bits
(one per block x block x block voxels, same order over the block grid).
"""
from __future__ import annotations

import hashlib
import json
import lzma
import math
import mmap
import os
import struct
import threading
import time

from . import datadir

HERE = os.path.dirname(os.path.abspath(__file__))
SIGHT_DIR = os.path.join(HERE, "map_sight")
MAGIC = b"SGT1"

_lock = threading.Lock()
_loaded: dict = {}          # map name -> Grid or None (no file), oldest first
GRIDS_KEPT = 4
# Nov 29: the server's "bot setup: sight grid" was still p50 0.9 s (max 2.2 s, 80 match starts in
# 20 h): 25 maps rotate through 4 kept grids, so most match starts unpacked one again (lzma, 20-60 MB), in every
# process on its own (main, match workers, PUGs) on a machine with ~0.5 GB free. Now each grid is
# unpacked once to CACHE_DIR (keyed by the .bin's own hash) and mapped from there: a match start opens a file,
# the processes share its pages, and the memory is the system's page cache, given back when short. MAPPED_KEPT
# grids stay open (mapped ones cost little). Without a cache folder (tests, tools): unpacked in memory as before.
CACHE_DIR = None             # else os.environ IRONSIGHT_SIGHT_CACHE (run_server serve: <data>/sight_cache)
MAPPED_KEPT = 40


# (Nov 29: the servers load new code without restarting, so run_server's IRONSIGHT_SIGHT_CACHE, set only at a
# start, wasn't there yet and every grid was unpacked again: Europe 46-230 ms at each match start. Without the
# variable the cache goes next to the server's other data, <app>/data/sight_cache, when that folder is there,
# as progress.py finds match_settings.json.)
DATA_DIR = datadir.DATA
SERVER_LAYOUT = os.path.basename(os.path.dirname(HERE)) == "server"     # <app>/server/sightline_dev (not a dev copy)


def _cache_dir():
    if CACHE_DIR is not None:
        return CACHE_DIR
    env = os.environ.get("IRONSIGHT_SIGHT_CACHE")
    if env:
        return env
    return os.path.join(DATA_DIR, "sight_cache") if SERVER_LAYOUT and os.path.isdir(DATA_DIR) else None


class Grid:
    def __init__(self, org, size, vox: float, block: int, bits: bytes, blocks: bytes):
        self.ox, self.oy, self.oz = (float(v) for v in org)
        self.sx, self.sy, self.sz = (int(v) for v in size)
        self.v = float(vox)
        self.k = int(block)
        self.bx = -(-self.sx // self.k)
        self.by = -(-self.sy // self.k)
        self.bz = -(-self.sz // self.k)
        self.bits = bits
        self.blocks = blocks

    def solid_at(self, p) -> bool:
        ix = int(math.floor((p[0] - self.ox) / self.v))
        iy = int(math.floor((p[1] - self.oy) / self.v))
        iz = int(math.floor((p[2] - self.oz) / self.v))
        if not (0 <= ix < self.sx and 0 <= iy < self.sy and 0 <= iz < self.sz):
            return False
        i = (ix * self.sy + iy) * self.sz + iz
        return bool((self.bits[i >> 3] >> (7 - (i & 7))) & 1)

    def floor_below(self, x: float, y: float, z: float, depth: float):
        """Top (cm) of the first solid voxel at or under (x, y, z), looking
        down at most depth cm; None if there is none."""
        ix = int(math.floor((x - self.ox) / self.v))
        iz = int(math.floor((z - self.oz) / self.v))
        if not (0 <= ix < self.sx and 0 <= iz < self.sz):
            return None
        iy = int(math.floor((y - self.oy) / self.v))
        lo = int(math.floor((y - depth - self.oy) / self.v))
        if iy >= self.sy:
            iy = self.sy - 1
        base = ix * self.sy
        for j in range(iy, max(lo, 0) - 1, -1):
            i = (base + j) * self.sz + iz
            if (self.bits[i >> 3] >> (7 - (i & 7))) & 1:
                return self.oy + (j + 1) * self.v
        return None

    def column_clear(self, x: float, z: float, y0: float, y1: float) -> bool:
        """clear() straight up from (x, y0, z) to (x, y1, z) with nothing skipped, y0 < y1: only that column's voxels. An
        end within a hair of a voxel's edge goes to clear() itself, so the two always answer alike."""
        v = self.v
        fx, fz = (x - self.ox) / v, (z - self.oz) / v
        if fx < 0 or fz < 0 or fx >= self.sx or fz >= self.sz:
            return True
        lo, hi = (y0 - self.oy) / v, (y1 - self.oy) / v
        if abs(lo - round(lo)) < 1e-3 or abs(hi - round(hi)) < 1e-3:
            return self.clear((x, y0, z), (x, y1, z), 0.0, 0.0)
        if hi < 0 or lo >= self.sy:
            return True
        sz, bits = self.sz, self.bits
        i = (int(fx) * self.sy + (int(lo) if lo > 0 else 0)) * sz + int(fz)
        for _ in range((int(lo) if lo > 0 else 0), min(self.sy, int(hi) + 1)):
            if (bits[i >> 3] >> (7 - (i & 7))) & 1:
                return False
            i += sz
        return True

    def clear(self, a, b, skip_a: float = 30.0, skip_b: float = 30.0) -> bool:
        """True when nothing solid lies between points a and b (cm), leaving
        out the first skip_a and the last skip_b cm (the spots the two ends
        stand in)."""
        v = self.v
        x0 = (a[0] - self.ox) / v
        y0 = (a[1] - self.oy) / v
        z0 = (a[2] - self.oz) / v
        dx = (b[0] - self.ox) / v - x0
        dy = (b[1] - self.oy) / v - y0
        dz = (b[2] - self.oz) / v - z0
        length = math.sqrt(dx * dx + dy * dy + dz * dz)
        if length < 1e-9:
            return True
        t0 = skip_a / v / length
        t1 = 1.0 - skip_b / v / length
        # clip to the grid's box: nothing outside it is solid
        for p, d, n in ((x0, dx, self.sx), (y0, dy, self.sy), (z0, dz, self.sz)):
            if abs(d) < 1e-12:
                if p < 0 or p >= n:
                    return True
                continue
            ta, tb = (0 - p) / d, (n - p) / d
            if ta > tb:
                ta, tb = tb, ta
            if ta > t0:
                t0 = ta
            if tb < t1:
                t1 = tb
        if t0 >= t1:
            return True
        k, sx, sy, sz = self.k, self.sx, self.sy, self.sz
        by, bz = self.by, self.bz
        bits, blocks = self.bits, self.blocks
        inf = math.inf
        eps = 1e-4 / length
        stx = 1 if dx > 0 else -1 if dx < 0 else 0
        sty = 1 if dy > 0 else -1 if dy < 0 else 0
        stz = 1 if dz > 0 else -1 if dz < 0 else 0
        ddx = abs(1.0 / dx) if stx else inf
        ddy = abs(1.0 / dy) if sty else inf
        ddz = abs(1.0 / dz) if stz else inf
        t = t0
        while t < t1:
            px, py, pz = x0 + dx * t, y0 + dy * t, z0 + dz * t
            ix = 0 if px <= 0 else sx - 1 if px >= sx else int(px)
            iy = 0 if py <= 0 else sy - 1 if py >= sy else int(py)
            iz = 0 if pz <= 0 else sz - 1 if pz >= sz else int(pz)
            cx, cy, cz = ix // k, iy // k, iz // k
            # where the ray leaves this block
            te = t1
            if stx:
                e = ((cx + (stx > 0)) * k - x0) / dx
                if e < te:
                    te = e
            if sty:
                e = ((cy + (sty > 0)) * k - y0) / dy
                if e < te:
                    te = e
            if stz:
                e = ((cz + (stz > 0)) * k - z0) / dz
                if e < te:
                    te = e
            c = (cx * by + cy) * bz + cz
            if (blocks[c >> 3] >> (7 - (c & 7))) & 1:
                # walk the voxels of this block
                ntx = ((ix + (stx > 0)) - x0) / dx if stx else inf
                nty = ((iy + (sty > 0)) - y0) / dy if sty else inf
                ntz = ((iz + (stz > 0)) - z0) / dz if stz else inf
                while True:
                    i = (ix * sy + iy) * sz + iz
                    if (bits[i >> 3] >> (7 - (i & 7))) & 1:
                        return False
                    if ntx < nty and ntx < ntz:
                        if ntx >= te:
                            break
                        ix += stx
                        ntx += ddx
                    elif nty < ntz:
                        if nty >= te:
                            break
                        iy += sty
                        nty += ddy
                    else:
                        if ntz >= te:
                            break
                        iz += stz
                        ntz += ddz
                    if not (0 <= ix < sx and 0 <= iy < sy and 0 <= iz < sz):
                        return True
            t = (te if te > t else t) + eps
        return True


def _body_size(head: dict) -> tuple[int, int]:
    sx, sy, sz = (int(v) for v in head["size"])
    k = int(head["block"])
    fine = (sx * sy * sz + 7) // 8
    blocks = (-(-sx // k) * -(-sy // k) * -(-sz // k) + 7) // 8
    return fine, blocks


def _mapped(path: str, raw: bytes, n: int, head: dict):
    """The unpacked body from CACHE_DIR (made the first time), mapped read-only; None when there's no cache."""
    cdir = _cache_dir()
    if not cdir:
        return None
    fine, blocks = _body_size(head)
    base = os.path.splitext(os.path.basename(path))[0]
    cpath = os.path.join(cdir, f"{base}-{hashlib.sha1(raw).hexdigest()[:16]}.raw")
    try:
        _HOW["how"] = "mapped"
        if not os.path.exists(cpath) or os.path.getsize(cpath) < fine + blocks:
            _HOW["how"] = "made"
            body = lzma.decompress(raw[8 + n:])
            if len(body) < fine + blocks:
                return None
            os.makedirs(cdir, exist_ok=True)
            tmp = f"{cpath}.{os.getpid()}.tmp"
            with open(tmp, "wb") as fh:
                fh.write(body)
            os.replace(tmp, cpath)
            for old in os.listdir(cdir):          # an older unpack of the same map (its .bin changed)
                if old.startswith(base + "-") and old.endswith(".raw") and old != os.path.basename(cpath):
                    try:
                        os.remove(os.path.join(cdir, old))
                    except OSError:
                        pass
        with open(cpath, "rb") as fh:
            mm = mmap.mmap(fh.fileno(), 0, access=mmap.ACCESS_READ)
        return mm
    except (OSError, ValueError, lzma.LZMAError):
        return None


def read(path: str, cache: bool = True) -> Grid:
    with open(path, "rb") as fh:
        raw = fh.read()
    if raw[:4] != MAGIC:
        raise ValueError("not a sight grid")
    n = struct.unpack_from("<I", raw, 4)[0]
    head = json.loads(raw[8:8 + n].decode("utf-8"))
    fine, blocks = _body_size(head)
    mm = _mapped(path, raw, n, head) if cache else None
    if mm is not None:
        view = memoryview(mm)
        g = Grid(head["org"], head["size"], head["vox"], head["block"], view[:fine], view[fine:fine + blocks])
        g.mapped = mm                     # (kept open as long as the grid)
        return g
    body = lzma.decompress(raw[8 + n:])
    view = memoryview(body)              # no copies: the big maps are ~45 MB
    return Grid(head["org"], head["size"], head["vox"], head["block"], view[:fine], view[fine:])


def write(path: str, org, size, vox: float, block: int, fine: bytes, blocks: bytes) -> None:
    head = json.dumps({"org": [float(v) for v in org], "size": [int(v) for v in size],
                       "vox": float(vox), "block": int(block)}).encode("utf-8")
    tmp = path + ".tmp"
    with open(tmp, "wb") as fh:
        fh.write(MAGIC + struct.pack("<I", len(head)) + head)
        fh.write(lzma.compress(fine + blocks, preset=9))
    os.replace(tmp, path)


LAST_ERROR: dict = {}      # map name -> why its grid couldn't be read (the last try)
# Nov 29 (netcode follow-up 2: the server's first match on a map still spent 1.2-2.4 s on "bot setup: sight grid" after
# the cache default, Europe 0-0.4 s): how each map's grid was last had, for the match_map event: "kept" (in
# memory), "mapped" (from the cache file), "made" (cache file written now), "unpacked" (no cache), with ms.
LAST_LOAD: dict = {}
_HOW = {"how": "unpacked"}


_parts: dict = {}           # small grids (moving map parts) -> Grid or None, kept


def part_for(name) -> Grid | None:
    """A small grid of a moving map part (hazards: Tower's turning centre,
    Oceanfront's ship), loaded once and kept. Not through grid_for, which
    keeps one map's grid at a time: two parts used together would read
    each other out of it on every sight check."""
    if not name:
        return None
    name = str(name)
    with _lock:
        if name in _parts:
            return _parts[name]
        try:
            g = read(os.path.join(SIGHT_DIR, os.path.basename(name) + ".bin"))
        except FileNotFoundError:
            g = None
        except (OSError, ValueError, lzma.LZMAError, MemoryError) as exc:
            LAST_ERROR[name] = repr(exc)[:200]
            return None
        _parts[name] = g
        return g


def grid_for(name) -> Grid | None:
    """The map's sight grid (loaded once, then kept), or None if it has none."""
    if not name:
        return None
    name = str(name)
    with _lock:
        if name in _loaded:
            _loaded[name] = _loaded.pop(name)      # most recently used last
            LAST_LOAD[name] = ("kept", 0)
            return _loaded[name]
        path = os.path.join(SIGHT_DIR, os.path.basename(name) + ".bin")
        t0 = time.monotonic()
        _HOW["how"] = "unpacked"
        try:
            g = read(path)
            LAST_LOAD[name] = (_HOW["how"] if getattr(g, "mapped", None) is not None else "unpacked",
                               round((time.monotonic() - t0) * 1000))
        except FileNotFoundError:
            g = None                       # no grid for this map: the 2D one is used
        except (OSError, ValueError, lzma.LZMAError, MemoryError) as exc:
            # Oct 29: a failed read was kept as "no grid" until the
            # next reload, so bots saw through every wall of that map for
            # match after match (a file being replaced by an update, short
            # memory). Not kept now: the next match tries again.
            LAST_ERROR[name] = repr(exc)[:200]
            return None
        LAST_ERROR.pop(name, None)
        # a grid is ~20 MB in memory. One map at a time until Nov 28: most
        # matches are on another map than the last, so the grid was unpacked
        # again at nearly every match start (the server's "bot
        # setup: map data" step p50 1.0 s, max 3.4 s, 60 in 11 h). The last
        # GRIDS_KEPT maps stay now (one server has ~2.3 GB free).
        kept = MAPPED_KEPT if getattr(g, "mapped", None) is not None else GRIDS_KEPT
        while len(_loaded) >= max(1, kept):
            _loaded.pop(next(iter(_loaded)))
        _loaded[name] = g
        return g
