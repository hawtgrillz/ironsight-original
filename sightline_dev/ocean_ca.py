# SPDX-License-Identifier: AGPL-3.0-only
"""Oceanfront's late-join object state (CA), as the official server sent it.

Nov 12 (a player, the
ship's hull above the water for a player who joined under way). The official
server sent every joiner a CA message right after EnterGame (61 of 61
Oceanfront recordings); ours sent none on this map. The game's parser
(scene vtable +0x170 -> 0x140314990 -> 0x140246bb0) reads three sections:

  S1  u16 n; n x (u64 key, u32 slot, u8-length name, u8 kind,
                   kind 1: f32 frame (seconds x 30) + u8 flag,
                   else: u32 ms + 64 bytes + u32)        -> animation tracks
  S2  u16 n; n x (u64 key, u8 kind, kind 1: u8 flag,
                   else: 64 bytes + u32)                  -> placed objects (0x140247850)
  S3  u16 n; n x (u64 key, u8 on)                         -> on/off trigger objects

What the official ones held (all 61 parse to the last byte):
- S1: seven looping ambient tracks (their values cover the whole cycle at
  random phases; a joiner at the round start got 0.0), plus the ship's and
  the crane's runs while they play: frame = seconds since the round start x 30.
- S2: nothing at the round start; once the ship has docked (its run ends at
  72.98 s) the same fifteen placed-object records in every recording, byte
  for byte; once the crane's run ends (185.02 s) its own record too.
- S3: the six mode objects (bomb sites; on only in a bomb mode), plus the six
  blockers that the round's own on/off events have touched, at their latest
  state (start_hide 0 s, br_bl_1off 41.05 s, br_bl_2off 53.08 s,
  tr_blockon 66.99 s: the same events and object keys as our tape).

Before the ship docks we leave S2 empty, as at the round start: the gates and
bridges' own events still reach a late joiner through map_ambient.history.
match_settings "ocean_join_ca" turns it on (off by default until tested).

A run that has ended (Dec 22, two real games side by side): the official records of an ended run (S2, kind 1: "at
its clip's end") ask the clip how long it is. In a game that has just loaded the map the clip isn't read yet, the
answer is 0, and the run plays once more from its first frame: joined at 200 s, the ship sailed in again and the
crane's containers stood where they are at the start, for 185 s; the big lock gate (73 s) stood shut for as long as
that after every join past 73 s. A run in S1 carries its own frame and was right in every game (joined at 100 and
150 s). So with ended_as_runs an ended run goes into S1 too, just before its last frame, and its S2 record stays out.
"""
from __future__ import annotations

import json
import os
import struct

MAP = 1007
# (Dec 14, again, a player.) The CA
# sets the ship's and the crane's runs where they are and places their docked parts, but the round start's own
# events (map_ambient.history, for the gates and bridges) went to the joiner after it and started both runs again
# from the sea: the ship sailed in for 73 s while its docked collision was already there. These are those two
# objects' keys in the 98 events (run_ani_ / fin_ani_ / main_ / act_trg_ start_ani...); with the CA sent they stay
# out of the joiner's catch-up.
CA_OBJECT_KEYS = frozenset((bytes.fromhex("00d200e414019394"),      # the lock gate (run_ani_start_anima2, 72.98 s)
                            bytes.fromhex("1cd200e4140193a4")))     # ship, crane, containers (run_ani_start_ani2ma1, 185.02 s)


def placed_at(elapsed_s: float) -> bool:
    """The CA for a join elapsed_s into the round places the docked ship's parts (S2: the gates, bridges, rails,
    floor and the ship's own record)."""
    return bool(DATA) and elapsed_s >= float(DATA.get("s2_docked_after_s", 1e9))


_TAPE_TIMES: dict = {}


def tape_after(events, key_of, since_s: float, until_s: float) -> set:
    """The keys (key_of(event)) of the tape's events that went out between since_s and until_s into the round:
    what happened after a join CA was made and must still reach that game."""
    if not _TAPE_TIMES or _TAPE_TIMES.get("n") != len(events or ()):
        times: dict = {}
        for ms, h in events or ():
            times.setdefault(key_of(bytes.fromhex(h)), []).append(ms / 1000.0)
        _TAPE_TIMES.clear()
        _TAPE_TIMES.update(n=len(events or ()), times=times)
    return {k for k, ts in _TAPE_TIMES["times"].items() if any(since_s < t <= until_s for t in ts)}


def tape_keys(events, key_of) -> set:
    """Every key of the tape's events."""
    tape_after(events, key_of, 0.0, 0.0)
    return set(_TAPE_TIMES["times"])


def ended_since(events, since_s: float, until_s: float) -> list:
    """The tape's fin_ani_ events of the ship and the crane between since_s and until_s into the round. A game that
    joined while one of them ran got the run in its CA; if the run ended while that game was still loading, its end
    never reached it (Dec 22: a join about a minute in: the ship arrives at 73 s)."""
    out = []
    for ms, h in events or ():
        if since_s < ms / 1000.0 <= until_s:
            b = bytes.fromhex(h)
            if covered(b) and b[2:2 + b[1]].startswith(b"fin_ani_"):
                out.append(b)
    return out


def covered(msg: bytes) -> bool:
    """A 98 event of an object the join CA already sets (CA_OBJECT_KEYS)."""
    if msg[:1] != b"\x98" or len(msg) < 2:
        return False
    n = msg[1]
    return bytes(msg[2 + n + 4:2 + n + 12]) in CA_OBJECT_KEYS
PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ocean_join_ca.json")
FRAMES_PER_SECOND = 30.0
END_MARGIN_S = 0.1       # an ended run is sent this long before its end: it plays out and stands as in everyone's game

try:
    with open(PATH, encoding="utf-8") as _fh:
        DATA = json.load(_fh)
except (OSError, ValueError):
    DATA = {}


def _on_off_states(events, elapsed_s: float, keys) -> dict:
    """{key hex: on} from the tape's on_off_* events played by elapsed_s,
    for the given object keys (latest event wins)."""
    want = {bytes.fromhex(k) for k in keys}
    out: dict = {}
    for ms, h in events or ():
        if ms / 1000.0 > elapsed_s:
            break
        b = bytes.fromhex(h)
        if len(b) < 2 or b[0] != 0x98:
            continue
        n = b[1]
        if not b[2:2 + n].startswith(b"on_off_"):
            continue
        body = b[2 + n:]
        # body: u32 0, u64 event object, zeros ..., u8 1, u8 count, 3 x 00,
        # then count x (u64 key, u8 state): found from the end, 9 bytes an entry
        for count in range(1, 9):
            start = len(body) - 9 * count
            if start < 5:
                break
            if body[start - 5] == 0x01 and body[start - 4] == count:
                for j in range(count):
                    e = body[start + 9 * j:start + 9 * (j + 1)]
                    if e[:8] in want:
                        out[e[:8].hex()] = e[8]
                break
    return out


def build(elapsed_s: float, events, bomb_mode: bool = False, bomb_too: bool = False,
          ended_as_runs: bool = False) -> bytes:
    """The CA message for a player joining elapsed_s seconds into the round
    (b"" for none). Not in a bomb mode: there the six mode objects' states
    (which bomb sites are up) changed from match to match in the official
    ones (5 S&D / Demolition recordings, 5 different sets), so it stays as
    it was; in every other mode (54 recordings) they were all off.
    bomb_too: one in a bomb mode as well, without those six (what isn't listed keeps the state the map's own round
    start gave it), so the ship is where it is for a late joiner there too ("ocean_join_ca_bomb").
    ended_as_runs: runs that have ended go as runs at their end, not as the official S2 record ("ocean_join_ended_runs",
    see above)."""
    if not DATA or elapsed_s <= 0 or (bomb_mode and not bomb_too):
        return b""
    s1 = [bytes.fromhex(h) for h in DATA.get("s1_loops", [])]
    ended = set()                          # objects whose ended run goes in S1
    for run in DATA.get("runs", []):
        end_s = float(run["end_s"])
        at = elapsed_s
        if ended_as_runs:
            at = min(elapsed_s, end_s - END_MARGIN_S)
            if elapsed_s >= end_s:
                ended.add(bytes.fromhex(run["key"]))
        if at < end_s:
            name = run["name"].encode()
            s1.append(bytes.fromhex(run["key"]) + struct.pack("<I", int(run["slot"])) + bytes([len(name)]) + name
                      + b"\x01" + struct.pack("<f", at * FRAMES_PER_SECOND) + b"\x00")
    s2: list[bytes] = []
    if elapsed_s >= float(DATA.get("s2_docked_after_s", 1e9)):
        s2 = [bytes.fromhex(h) for h in DATA.get("s2_docked", [])]
        if elapsed_s >= float(DATA.get("s2_crane_done_after_s", 1e9)) and DATA.get("s2_crane_done"):
            s2.append(bytes.fromhex(DATA["s2_crane_done"]))
        s2 = [r for r in s2 if r[:8] not in ended]
    s3 = [] if bomb_mode else [bytes.fromhex(k) + b"\x00" for k in DATA.get("s3_base", [])]
    tracked = DATA.get("s3_tracked", [])
    states = _on_off_states(events, elapsed_s, tracked)
    for k in tracked:
        if k in states:
            s3.append(bytes.fromhex(k) + bytes([1 if states[k] else 0]))
    return (b"\xca" + struct.pack("<H", len(s1)) + b"".join(s1)
            + struct.pack("<H", len(s2)) + b"".join(s2)
            + struct.pack("<H", len(s3)) + b"".join(s3))


def parse(p: bytes) -> tuple[list, list, list]:
    """(S1, S2, S3) of a CA payload; raises on a malformed one (tests)."""
    o = 1
    s1, s2, s3 = [], [], []
    n = struct.unpack_from("<H", p, o)[0]
    o += 2
    for _ in range(n):
        key = p[o:o + 8]
        slot = struct.unpack_from("<I", p, o + 8)[0]
        o += 12
        ln = p[o]
        name = p[o + 1:o + 1 + ln].decode("latin-1")
        o += 1 + ln
        kind = p[o]
        o += 1
        if kind == 1:
            s1.append((key.hex(), slot, name, struct.unpack_from("<f", p, o)[0], p[o + 4]))
            o += 5
        else:
            s1.append((key.hex(), slot, name, kind))
            o += 72
    n = struct.unpack_from("<H", p, o)[0]
    o += 2
    for _ in range(n):
        key = p[o:o + 8]
        kind = p[o + 8]
        o += 9 + (1 if kind == 1 else 68)
        s2.append((key.hex(), kind))
    n = struct.unpack_from("<H", p, o)[0]
    o += 2
    for _ in range(n):
        s3.append((p[o:o + 8].hex(), p[o + 8]))
        o += 9
    if o != len(p):
        raise ValueError(f"CA: {len(p) - o} bytes left over")
    return s1, s2, s3
