# SPDX-License-Identifier: AGPL-3.0-only
"""Map object keys: the 8-byte ids that the level files (.bsn records) and
match messages (98 trigger events, c4 / cb / CA states) use for map objects
are the object's name, packed: top nibble = length (at most 10), then 6 bits
a character from bit 54 down (a-z = 0-25, 0-9 = 26-35, _ = 36), as a
little-endian u64. Found Nov 12 (dom_a = 000000004032ce50, scp_rdy_b =
40406243443e8294); e.g. Oceanfront's crane run key 00d2006403108293 is
"ocean_ani" and 0000009ba6915160 "br_001".

  python3 objkeys.py                 # self-check
"""


def code(c: str) -> int:
    if 'a' <= c <= 'z':
        return ord(c) - 97
    if '0' <= c <= '9':
        return 26 + ord(c) - 48
    if c == '_':
        return 36
    raise ValueError(c)


def key(name: str) -> bytes:
    name = name.lower()
    if len(name) > 10:
        raise ValueError(name)
    v = len(name) << 60
    for i, c in enumerate(name):
        v |= code(c) << (54 - 6 * i)
    return v.to_bytes(8, 'little')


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


if __name__ == '__main__':
    for nm, h in {'dom_a': '000000004032ce50', 'scp_rdy_b': '40406243443e8294', 'target_a': '000090136144c084'}.items():
        assert key(nm).hex() == h, (nm, key(nm).hex())
        assert name_of(bytes.fromhex(h)) == nm
    print('ok', key('sz_take_a').hex(), name_of(bytes.fromhex('00d2006403108293')), name_of(bytes.fromhex('0000009ba6915160')))
