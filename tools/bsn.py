#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-only
"""Read and write Ironsight level scene files (.bsn, "LEVL" v0x4c), byte for byte.

Format (RE'd Nov 15 from ironsight.exe: body reader 0x140476f70, node list
0x14046de40, node factory 0x14046e150, base node reader 0x14046d8a0):

  "LEVL", u32 version, u32 node count, nodes, u32 link count + 80-byte
  links (u32 a, u32 b node indices, 8 bytes, 64-byte matrix), then
  level meshes      [6 flag bytes, u32, u32, path]          (#optN.msh, the baked map)
  physics           [pos 3f, quat 4f, scale 3f, u8, 8-byte material, .phs path]
  light probes      [120 bytes: pos + 27 SH floats]
  reflection probes [pos 3f, 12 floats (box + centre), cubemap path]
  two byte blobs (u32 length each), the nav mesh path, u32 n + n layer paths
  (.lyr: read by name and thrown away by this game version).

Every node: u32 type, then the base (u32 4, 8-byte key = packed name, see
objkeys.py, pos 3f, rot 3f degrees, scale 3f, u8 flag), u32 version, its
type's body. World = pos + (v * scale) @ (Rx(a) Ry(b) Rz(c)) (0x1403a4980).
Types by name: 0 mesh (model .b3d + MTRL materials), 1 plight, 3 decal,
4 effect, 6 water, 7 spawn, 8 trigger, 9 obstacle, 10 ladder, 11 waypoint,
12 wind, 13 dlight (sun), 14 anchor, 15 sound, 16 sky, 17 blocker,
18 sound volume, 21 env (fog, colour grading), 24 terrain (.trn, .phs),
25/26 trigger kinds, 27 hud icon / interact, 28 camera, 30 guide,
34 flare, 35 destructible model, 38 item spawn.

All 23 maps of the game's packages parse to their last byte and write back
identical (Nov 15), and since Dec 6 the 19 of the 2019 Steam build (the owner's old
depot: environment nodes v9, sound nodes v2). Used for the Riverside / Apartment rebuild.

    python3 bsn.py MAP.bsn            # summary
    python3 bsn.py MAP.bsn --check    # parse, write back, compare
"""
import struct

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

class Scene:
    def __init__(s, d):
        if d[:4] != b'LEVL':
            raise Err('not LEVL')
        s.d = d
        s.version = struct.unpack_from('<I', d, 4)[0]
        r = R(d, 8)
        n = r.u32()
        s.nodes = []
        for i in range(n):
            s.nodes.append(node(r))
        s.nodes_end = r.o
        nl = r.u32()
        s.links = [r.take(80) for _ in range(nl)]
        s.tail_start = r.o
        s.sections = []  # (name, start, end, count)
        for name, item in (('meshes', [6, 4, 4, 's']), ('physics', [12, 16, 12, 1, 8, 's']),
                           ('list4', [120]), ('list5', [12, 48, 's']), ('flags6', [1]), ('flags7', [1])):
            a = r.o; c = r.u32()
            for _ in range(c):
                ops(r, item)
            s.sections.append((name, a, r.o, c))
        a = r.o; s.navmesh = r.string(); s.sections.append(('navmesh', a, r.o, 1))
        a = r.o; c = r.u32(); s.layers = [r.string() for _ in range(c)]; s.sections.append(('layers', a, r.o, c))
        s.end = r.o
        if r.o != len(d):
            raise Err('trailing %d bytes at %#x' % (len(d) - r.o, r.o))

    def node_types(s):
        import collections
        return collections.Counter(t for t, _, _ in s.nodes)


# ---------------------------------------------------------------- structured model + writer
SECTION_ITEMS = (('meshes', [6, 4, 4, 's']), ('physics', [12, 16, 12, 1, 8, 's']),
                 ('probes', [120]), ('reflections', [12, 48, 's']))

def pack_str(b):
    if isinstance(b, str):
        b = b.encode('ascii')
    return struct.pack('<I', len(b)) + b

class Node:
    """One scene node, kept as its exact bytes (type u32 first)."""
    def __init__(s, raw):
        s.raw = bytearray(raw)
    @property
    def type(s): return struct.unpack_from('<I', s.raw, 0)[0]
    @property
    def key(s): return bytes(s.raw[8:16])
    @key.setter
    def key(s, k): s.raw[8:16] = k
    def _v(s, o): return struct.unpack_from('<3f', s.raw, o)
    def _sv(s, o, v): struct.pack_into('<3f', s.raw, o, *v)
    pos = property(lambda s: s._v(16), lambda s, v: s._sv(16, v))
    rot = property(lambda s: s._v(28), lambda s, v: s._sv(28, v))
    scale = property(lambda s: s._v(40), lambda s, v: s._sv(40, v))
    @property
    def version(s): return struct.unpack_from('<I', s.raw, 53)[0]
    def model(s):
        """type 0 / 35: the model path"""
        o = 57 + (10 if s.type == 0 else 6)
        n = struct.unpack_from('<I', s.raw, o)[0]
        return bytes(s.raw[o + 4:o + 4 + n]).decode('ascii', 'replace')
    def set_model(s, path):
        o = 57 + (10 if s.type == 0 else 6)
        n = struct.unpack_from('<I', s.raw, o)[0]
        s.raw[o:o + 4 + n] = pack_str(path)

class Level:
    def __init__(s, d):
        sc = Scene(d)
        s.version = sc.version
        s.nodes = [Node(d[a:b]) for _, a, b in sc.nodes]
        s.links = list(sc.links)
        s.lists = {}
        sec = {n: (a, b, c) for n, a, b, c in sc.sections}
        names = {'meshes': 'meshes', 'physics': 'physics', 'probes': 'list4', 'reflections': 'list5'}
        for name, spec in SECTION_ITEMS:
            a, b, c = sec[names[name]]
            r = R(d, a + 4); items = []
            for _ in range(c):
                st = r.o; ops(r, spec); items.append(bytes(d[st:r.o]))
            assert r.o == b
            s.lists[name] = items
        a, b, c = sec['flags6']; s.blob6 = bytes(d[a + 4:b])
        a, b, c = sec['flags7']; s.blob7 = bytes(d[a + 4:b])
        s.navmesh = sc.navmesh
        s.layers = list(sc.layers)

    def to_bytes(s):
        out = [b'LEVL', struct.pack('<II', s.version, len(s.nodes))]
        out += [bytes(n.raw) for n in s.nodes]
        out.append(struct.pack('<I', len(s.links))); out += s.links
        for name, _ in SECTION_ITEMS:
            items = s.lists[name]
            out.append(struct.pack('<I', len(items))); out += items
        out += [struct.pack('<I', len(s.blob6)), s.blob6, struct.pack('<I', len(s.blob7)), s.blob7]
        out.append(pack_str(s.navmesh))
        out.append(struct.pack('<I', len(s.layers))); out += [pack_str(x) for x in s.layers]
        return b''.join(out)

def physics_item(pos, quat, scale, path, flag=0, material=b'\0' * 8):
    return struct.pack('<3f4f3fB', *pos, *quat, *scale, flag) + material + pack_str(path)

def mesh_item(path, flags=b'\x00\x01\x00\x00\x00\x00', a=0xffffffff, b=0xffffffff):
    return flags + struct.pack('<II', a, b) + pack_str(path)


def main(argv):
    if len(argv) < 2:
        print(__doc__); return 2
    d = open(argv[1], 'rb').read()
    lv = Level(d)
    import collections
    kinds = collections.Counter(n.type for n in lv.nodes)
    print(f"{argv[1]}: {len(lv.nodes)} nodes {dict(sorted(kinds.items()))}, {len(lv.links)} links, "
          + ", ".join(f"{len(v)} {k}" for k, v in lv.lists.items()))
    if '--check' in argv:
        same = lv.to_bytes() == d
        print('writes back identical' if same else 'DIFFERENT when written back')
        return 0 if same else 1
    return 0


if __name__ == '__main__':
    import sys
    raise SystemExit(main(sys.argv))
