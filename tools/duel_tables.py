#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-only
"""Read the two Duel maps' spawn points and breakable objects out of an installed Ironsight.

    python duel_tables.py GAME_FOLDER [OUT.json]

GAME_FOLDER holds data\\map_duel.wpg and data\\map_airport_duel.wpg. They are only read. OUT.json (default
duel_tables.json beside this script) gets, per map: "spawns" [[name, group, x, y, z]], "breakables" [[name, model]].
Nothing else is read, written or sent. Only Python's own library. The parser is the one of tools/bsn.py.
"""
import json
import mmap
import os
import struct
import sys
import zlib

MAPS = ("duel", "airport_duel")


def name_of(k: bytes):
    v = int.from_bytes(k, 'little')
    n = v >> 60
    if not 0 < n <= 10:
        return None
    out = []
    for i in range(n):
        c = (v >> (54 - 6 * i)) & 63
        if c < 26:
            out.append(chr(97 + c))
        elif c < 36:
            out.append(chr(48 + c - 26))
        elif c == 36:
            out.append('_')
        else:
            return None
    return ''.join(out)


class Err(Exception):
    pass

class R:
    def __init__(s, d, o=0):
        s.d = d; s.o = o
    def take(s, n):
        if s.o + n > len(s.d):
            raise Err('eof at %#x (+%d)' % (s.o, n))
        b = s.d[s.o:s.o + n]; s.o += n; return b
    def u8(s): return s.take(1)[0]
    def u32(s): return struct.unpack('<I', s.take(4))[0]
    def f32(s): return struct.unpack('<f', s.take(4))[0]
    def string(s):
        n = s.u32()
        if n > 4096:
            raise Err('string len %d at %#x' % (n, s.o - 4))
        return s.take(n)

def ops(r, spec):
    for op in spec:
        if op == 's':
            r.string()
        else:
            r.take(op)

def material(r):
    if r.u32() != 0x4c52544d:
        raise Err('MTRL tag at %#x' % (r.o - 4))
    v = r.u32()
    if v == 10:
        ops(r, [4, 4, 8, 8, 8, 4, 8, 8, 8, 8, 4, 4, 16, 8, 24] + ['s'] * 10 + [16, 8])
    elif v == 9:
        ops(r, [4, 4, 8, 8, 8, 4, 8, 8, 8, 8, 4, 4] + ['s'] * 9 + [16, 8])
    else:
        raise Err('MTRL version %d at %#x' % (v, r.o - 4))
    return v

def materials(r):
    n = r.u32()
    if n > 256:
        raise Err('material count %d at %#x' % (n, r.o - 4))
    for _ in range(n):
        material(r)
    return n

BASE = 49  # u32 4, key 8, pos 3f, rot 3f (deg), scale 3f, u8 flag

def base(r):
    if r.u32() != 4:
        raise Err('base version at %#x' % (r.o - 4))
    r.take(BASE - 4)

def t0(r, v):  # model object
    if v < 0x16:
        raise Err('type0 v%d' % v)
    r.take(10); r.string(); materials(r); ops(r, [8, 4, 4, 1, 1, 1, 1, 1, 1, 8, 8])

def t1(r, v):
    ops(r, [1, 8, 8, 4, 4, 8] if v >= 5 else [1, 8, 4, 4, 8])

def t2(r, v):
    t1(r, v); r.take(4)

def t3(r, v):  # decal
    ops(r, [1, 1, 1, 4, 4, 's', 's', 's', 8, 4, 4, 8, 4, 8, 8, 8, 1])

def t4(r, v):
    if v == 3:
        raise Err('type4 v3')
    ops(r, ['s', 1, 1, 4, 8])

def matsets(r):
    n = r.u32()
    if n > 64:
        raise Err('matset count %d at %#x' % (n, r.o - 4))
    for _ in range(n):
        materials(r)

def t5(r, v):
    ops(r, [1, 1, 's']); materials(r); r.take(12)

def t35(r, v):  # animated / skinned model
    if v != 8:
        raise Err('type35 v%d' % v)
    ops(r, [1, 1, 1, 1, 1, 1, 's']); matsets(r); ops(r, [4, 4, 1, 1, 1, 8, 8])

def t21(r, v):
    if v == 9:   # the 2019 Steam build (Dec 6): one string, 32 bytes, the colour-grading .cds
        ops(r, [1, 4, 4, 68, 64, 's', 32, 's']); return
    if v < 10:
        raise Err('type21 v%d' % v)
    ops(r, [1, 4, 4, 68, 64, 's', 16, 8, 4, 's', 's', 16])

def t15(r, v):  # sound
    ops(r, ['s', 20] if v <= 2 else ['s', 4, 8, 4, 4, 4])   # v2: the 2019 Steam build

def t25(r, v):  # type 8 body + extra block
    ops(r, [1, 4]); v2 = r.u32(); ops(r, [4, 4, 4] + ([4] if v2 >= 2 else []))

def t26(r, v):
    ops(r, [1, 4, 4, 8, 4, 12, 12, 1, 's', 4])

def t6(r, v):  # water plane
    ops(r, [16, 4, 4, 4, 4, 16, 16, 12, 12, 4, 4, 's', 's', 's', 4, 1, 's', 's'])

SPEC = {
    0: t0, 1: t1, 2: None, 3: t3, 4: t4, 5: t5, 6: t6, 21: t21, 35: t35,
    13: [2, 8, 16, 8], 16: [1, 's', 8, 's', 8], 28: [2, 8, 4, 4, 4, 4, 4, 4, 8, 4, 4, 4, 4],
    37: [4, 4, 4, 4, 12, 4, 8, 8, 's', 's', 's', 's'],
    7: [4], 8: [1, 4], 9: [12, 4, 1, 1, 12, 12], 10: [12, 4], 11: [8, 4, 8], 12: [1],
    14: [4, 4], 15: t15, 17: [4, 1], 18: [4, 8, 4, 1, 4],
    24: ['s', 's', 64], 25: t25, 26: t26, 27: [4, 8, 4, 4, 4, 4, 8, 4, 4],
    30: ['s', 4, 4, 4, 4], 34: ['s', 16, 8, 4, 8], 38: [4, 4, 4, 4, 4, 4, 4],
}

def node(r):
    """Read one node; returns (type, start, end)."""
    s = r.o
    t = r.u32()
    if t == 2:  # type 2 = type 1 body + u32
        base(r); v = r.u32(); t2(r, v); return t, s, r.o
    base(r)
    v = r.u32()
    sp = SPEC.get(t, 'missing')
    if sp == 'missing' or sp is None:
        raise Err('no spec for type %d (v%d) at %#x' % (t, v, s))
    if callable(sp):
        sp(r, v)
    else:
        ops(r, sp)
    return t, s, r.o


def level_bytes(path, name):
    with open(path, "rb") as fh, mmap.mmap(fh.fileno(), 0, access=mmap.ACCESS_READ) as d:
        if d[:4] != b"RPKG":
            raise Err("not an RPKG archive")
        for i in range(struct.unpack_from("<I", d, 136)[0]):
            o = 140 + i * 140
            entry = d[o:o + 128].split(b"\0")[0].decode("latin-1").lower()
            at, size, flags = struct.unpack_from("<III", d, o + 128)
            if not entry.endswith("\\" + name + ".bsn"):
                continue
            raw = d[at:at + size]
            if flags & 2:
                raise Err("the level file is encrypted")
            if flags & 1:
                want = struct.unpack_from("<I", raw)[0]
                raw = zlib.decompress(raw[4:])
                if len(raw) != want:
                    raise Err("the level file is cut short")
            return raw
    raise Err("no level file in the archive")


def read_level(d):
    if d[:4] != b"LEVL":
        raise Err("not a level file")
    r = R(d, 8)
    spawns, breakables = [], []
    for _ in range(r.u32()):
        kind, start, _end = node(r)
        name = name_of(bytes(d[start + 8:start + 16]))
        if kind == 7:
            x, y, z = struct.unpack_from("<3f", d, start + 16)
            spawns.append([name, struct.unpack_from("<I", d, start + 57)[0], round(x, 2), round(y, 2), round(z, 2)])
        elif kind == 35:
            n = struct.unpack_from("<I", d, start + 63)[0]
            breakables.append([name, bytes(d[start + 67:start + 67 + n]).decode("ascii", "replace").lower()])
    return {"spawns": spawns, "breakables": breakables}


def main(argv):
    if len(argv) not in (2, 3):
        print(__doc__)
        return 2
    out = argv[2] if len(argv) == 3 else os.path.join(os.path.dirname(os.path.abspath(__file__)), "duel_tables.json")
    result, bad = {}, 0
    for name in MAPS:
        try:
            result[name] = read_level(level_bytes(os.path.join(argv[1], "data", "map_%s.wpg" % name), name))
            print("%s: %d spawn points, %d breakables" % (name, len(result[name]["spawns"]), len(result[name]["breakables"])))
        except (OSError, Err, struct.error, zlib.error) as exc:
            bad += 1
            result[name] = {"error": type(exc).__name__ + ": " + (str(exc) if isinstance(exc, Err) else "")}
            print("%s: %s" % (name, result[name]["error"]))
    with open(out, "w", encoding="utf-8") as fh:
        json.dump(result, fh, indent=1)
    print("wrote", out)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
