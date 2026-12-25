# SPDX-License-Identifier: AGPL-3.0-only
"""Build sightline_dev/match_template.bin: the parts of one recorded official match the server uses as its template.

The server copies the shape of a match's opening and of the lobby's data from a recording (login_flow._replay_records).
It reads only the messages between EnterGame (77) and the start (78), and the ones after the last EnterLobby (2e), so
a server that isn't ours needs no recording: this file holds just those, with every player's and clan's name replaced
by a made-up one of the same length ("Player1"), and with nothing from the match itself.

    python3 -I tools/build_match_template.py 17.rep sightline_dev/match_template.bin
"""
from __future__ import annotations

import struct
import sys

MAGIC = b"Ironsight Revival match template"


def records(d: bytes) -> list:
    def chain(i):
        out = []
        while i < len(d):
            if i + 7 > len(d):
                return None
            kind, dt, n = struct.unpack_from("<BIH", d, i)
            if n == 0 or n > 8192 or i + 7 + n > len(d) or dt > 600000 or kind > 4:
                return None
            out.append((kind, dt, d[i + 7:i + 7 + n]))
            i += 7 + n
        return out

    for start in range(0x40, min(len(d), 0x40000)):
        recs = chain(start)
        if recs and len(recs) > 20:
            return recs
    raise SystemExit("no records in this file")


def _wstr(p: bytes, i: int) -> tuple[bytes, int]:
    n = p[i]
    return p[i + 1:i + 1 + n], i + 1 + n


def names_in(recs) -> list[bytes]:
    """Every player and clan name: in the AddPlayers (af: u32 id, wstr name, wstr clan) and the recorded player's
    own at the end of EnterGame (77: ..., wstr name, wstr clan)."""
    out = []
    for kind, _dt, p in recs:
        if kind == 0 and p[0] == 0x77:
            for i in range(len(p) - 4, 23, -1):
                try:
                    name, j = _wstr(p, i)
                    clan, end = _wstr(p, j)
                except IndexError:
                    continue
                if end == len(p) and len(name) >= 4 and len(name) % 2 == 0 and name[1::2] == bytes(len(name) // 2):
                    out += [x for x in (name, clan) if len(x) >= 4 and x not in out]
                    break
        if kind == 0 and p[0] == 0xAF:
            name, i = _wstr(p, 5)
            clan, _ = _wstr(p, i)
            out += [x for x in (name, clan) if len(x) >= 4 and x not in out]
    return out


def made_up(n: int, size: int) -> bytes:
    """A made-up name of `size` bytes (UTF-16)."""
    return (f"Player{n}" + "x" * 32)[:size // 2].encode("utf-16-le") if size // 2 >= 7 else \
        (f"P{n}" + "x" * 8)[:size // 2].encode("utf-16-le")


def first_states(recs, entities) -> bytes:
    """One movement message (c7) with the first state (mask 02, 31 bytes) of each of these entities, as
    login_flow._recorded_states finds them; empty when there are none."""
    first = {}
    for kind, _dt, p in recs:
        if kind != 0 or p[0] != 0xC7:
            continue
        o = 1
        while o + 31 <= len(p) and p[o] == 0x02:
            first.setdefault(struct.unpack_from("<I", p, o + 1)[0], p[o:o + 31])
            o += 31
    got = [first[e] for e in entities if e in first]
    return b"\xc7" + b"".join(got) if got else b""


def no_addresses(p: bytes) -> bytes:
    """The lobby's server list (0b: per region 4 bytes address, u16 port, str key, str name) with zeros for the addresses and
    ports: the publisher's closed servers, which nobody reads (login_flow._LOBBY_SKIP; the server sends its own list)."""
    if p[:1] != b"\x0b":
        return p
    out, i = bytearray(p), 1
    while i < len(p):
        out[i:i + 6] = bytes(6)
        i += 6
        for _ in range(2):
            i += 1 + p[i]
    if i != len(p):
        raise SystemExit("the server list (0b) isn't as expected")
    return bytes(out)


def _entity(af: bytes) -> int:
    """The entity of an AddPlayer (af): after the id, the name, the clan and one byte."""
    _name, i = _wstr(af, 5)
    _clan, i = _wstr(af, i)
    return struct.unpack_from("<I", af, i + 1)[0]


def build(d: bytes) -> bytes:
    recs = records(d)
    first = next(i for i, r in enumerate(recs) if r[0] == 0 and r[2][0] == 0x77)
    ready = next(i for i, r in enumerate(recs) if i > first and r[0] == 0 and r[2][0] == 0x78)
    lobby = max(i for i, r in enumerate(recs) if r[0] == 0 and r[2][:1] == b"\x2e")
    # what the recorded player's own game sent (kind 2) isn't read; 3a is the room's stale info, with its title
    # 48 is the voice chat's sign-in (the recorded player's account number and signed tokens; the service is gone)
    opening = [r for r in recs[first:ready + 1] if r[0] == 0 and r[2][0] not in (0x3A, 0x48)]
    states = first_states(recs, [_entity(r[2]) for r in opening if r[2][0] == 0xAF])
    # after the opening (78) and before the lobby (2e): the server sends neither of them this message
    keep = opening + ([(0, 0, states)] if states else []) + [r for r in recs[lobby:]
                                                               if r[0] == 0 and r[2][0] not in (0x3A, 0x48)]
    swaps = [(x, made_up(k + 1, len(x))) for k, x in enumerate(sorted(names_in(keep), key=len, reverse=True))]
    head = MAGIC + bytes(0x40 - len(MAGIC))
    out = [head]
    for _kind, _dt, p in keep:
        for old, new in swaps:
            p = p.replace(old, new)
        p = no_addresses(p)
        out.append(struct.pack("<BIH", 0, 0, len(p)) + p)
    return b"".join(out)


if __name__ == "__main__":
    data = build(open(sys.argv[1], "rb").read())
    open(sys.argv[2], "wb").write(data)
    print(len(data), "bytes,", len(records(data)), "messages")
