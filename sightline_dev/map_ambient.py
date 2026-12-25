# SPDX-License-Identifier: AGPL-3.0-only
"""The map scripts that run on their own during a round: Titan's rocket test
(engine run-up, then the blast with camera shake and the pit's death zone for
10 s, every 73 s), the Biolab and Station trains, Dam's water and cranes,
Outpost's fences...

Mart and Airport have none (in 70 official TDM recordings nothing came after
the opening). Their tapes had been built from Search and Destroy recordings
and held nothing but its round reset (mission layers off, doors and props),
played every 65 / 57 s in every mode, beside our own round resets; taken out
Nov 1, and the tool now ends a round at the next round start. Island's tape
was Search and Destroy's planted-bomb loop at B (main_inst_b_lp and its two
waits), every 106 s in every mode: gone too.

The official server played them from the round start (98 main_start_trg):
trigger events 98 and trigger states c4 to everyone. Ours sent none (Oct 23; the game plays Titan's rocket test on its own too, so this mainly keeps
the server's map state like the official one).

map_ambient.json (tools/map_ambient_from_replays.py) holds each map's tape:
[ms from the round start, payload hex] from the longest official round, and
the cycle ("period", ms) to go round again when a round outlasts the tape.

Some events (fin_*/run_ani_* on Outpost, Station...) carry a game time
at body+17 from the recording's clock; they go out moved onto ours (the
recording's clock at its round start is taken from the tape itself), and
login_flow._event_restamp then puts them on each player's clock.

A map whose script runs once rather than in a cycle (Oceanfront: the ship
docks, then the gates open and the bridges come down, 27 to 53 s in) keeps
what it has played this round; a player whose game comes in after that gets
all of it (history, through login_flow.map_catch_up). Only the first
player to move had seen the start of the script: the others' games were
still loading the map, so the gates and bridges never moved for them and the
blockers stayed up (Oct 27).
"""
from __future__ import annotations

import bisect
import json
import os
import statistics
import struct
import time

from . import matchstate as _matchstate

PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "map_ambient.json")
MAX_SECONDS = 3600
CATCH_UP_SECONDS = 30.0    # events more overdue than this (a long stall) are skipped, not burst out
LATE_START_SECONDS = 2.0   # first tick this long after the round start: carry on from there
TIME_AT = 17
HISTORY_MAX = 800          # events kept per round for late games (Oceanfront plays 127)

try:
    with open(PATH, encoding="utf-8") as _fh:
        DATA = json.load(_fh)
except (OSError, ValueError):
    DATA = {}

# Riverside's bridge (Nov 20, the owner). The map was never released,
# so no recording has its script: this tape is made from riverside.trg. Its server trigger check_bridge_trigger (on
# trigger object t_bridge, bound to bridge_2) sets t_bridge's flag, starts bridge_2's animation (the deck breaking,
# with the buses and a car on it), plays the siren and boom1..boom11; when the animation is over, bridge_finish ends
# it. The game's other trigger, bridge_trigger, runs in each game: once t_bridge's flag is 1 it shows the broken
# bridge and hides the whole one, the buses, their doors, the truck and the charges (riverside.lua). The rebuilt
# level has those objects under those names from test launcher (gen_v3 BRIDGE_SET). The events are
# laid out like the official ones (body: player 0, the trigger object's key, 06, its state's time and flag: a start
# carries the state from before, a finish the new one, flag 1). It goes BRIDGE_AT_S into the match; a player who
# joins later gets both events (history: a one-off script). Riverside is played only where the unused maps are on.
RIVERSIDE = 1012
BRIDGE_AT_S = 300.0
BRIDGE_FINISH_AFTER_S = 15.0
BRIDGE_OBJECT = "t_bridge"


def _name_key(name: str) -> bytes:
    v = len(name) << 60
    for i, c in enumerate(name.lower()):
        v |= (ord(c) - 97 if "a" <= c <= "z" else 26 + ord(c) - 48 if "0" <= c <= "9" else 36) << (54 - 6 * i)
    return v.to_bytes(8, "little")


def trigger_event(name: str, obj: str, flag: int = 0, game_ms: int = 0) -> bytes:
    """A 98 trigger event as the official server sent them (42-byte body, no objects listed)."""
    body = (struct.pack("<I", 0) + _name_key(obj) + b"\x06" + b"\x00" * 4 + struct.pack("<I", game_ms & 0xFFFFFFFF)
            + bytes([flag & 0xFF]) + b"\x00" * 15 + b"\x01" + struct.pack("<I", 0))
    n = name.encode("ascii")
    return b"\x98" + bytes([len(n)]) + n + body


def _made_tapes() -> dict:
    at = int(BRIDGE_AT_S * 1000)
    fin = at + int(BRIDGE_FINISH_AFTER_S * 1000)
    return {str(RIVERSIDE): {
        "events": [[at, trigger_event("check_bridge_trigger", BRIDGE_OBJECT, 0).hex()],
                   [fin, trigger_event("bridge_finish", BRIDGE_OBJECT, 1).hex()]],
        "period": None, "end": fin, "made": "riverside.trg (no recording)"}}


for _k, _v in _made_tapes().items():
    DATA.setdefault(_k, _v)

# kept across a reload of the server code (login_flow reloads this module)
_S: dict = _matchstate.__dict__.setdefault(
    "MAP_AMBIENT_STATE", {"map": None, "start": None, "times": [], "msgs": [], "next": 0, "base": None})


def reset(map_id=None) -> None:
    """A new match: nothing plays until the round starts."""
    _S.update({"map": map_id, "start": None, "times": [], "msgs": [], "next": 0, "base": None,
               "sent": {}})


def one_off(map_id) -> bool:
    """The map's script runs once (no cycle to go round again)."""
    tape = DATA.get(str(map_id))
    return bool(tape and tape.get("events") and not tape.get("period"))


def _key(p: bytes) -> bytes:
    """What a later message of the same kind replaces: a trigger event by its
    name, a trigger state (c4) by its object."""
    if p[:1] == b"\x98" and len(p) > 2:
        return p[:2 + p[1]]
    return p[:9]


_ONCE_KEYS: dict = {}


def once_keys(map_id) -> set:
    """The events a cycling script plays only once in its tape (Outpost's
    storm: the fan coming down, the boom, the dust; 358 of its 491). A
    player who joins after them must still get what they left behind."""
    key = str(map_id)
    if key not in _ONCE_KEYS:
        tape = DATA.get(key) or {}
        counts: dict = {}
        for _t, h in tape.get("events") or []:
            try:
                k = _key(bytes.fromhex(h))
            except ValueError:
                continue
            counts[k] = counts.get(k, 0) + 1
        _ONCE_KEYS[key] = {k for k, n in counts.items() if n == 1}
    return _ONCE_KEYS[key]


def history(map_id) -> list:
    """What a player joining now must be sent, in the order it went out: for
    a one-off script everything it has played this round (the latest of each
    event); for a cycling one the events it plays only once (once_keys).
    Oct 30, a player: a player who joined Outpost after its storm still saw the
    fan standing and the wall whole, and the bots' world differed from theirs."""
    if _S.get("map") != map_id or _S.get("start") is None:
        return []
    if (DATA.get(str(map_id)) or {}).get("history") is False:
        # nothing on this map happens only once but its round start, which
        # a joiner gets anyway (Station's tape, rebuilt Nov 1: its round
        # start and first train wait appear once in it now)
        return []
    sent = list(_S.get("sent", {}).values())
    if one_off(map_id):
        return sent
    keep = once_keys(map_id)
    # and the latest of the events that set a moving part's place (Dam's
    # cranes: start time and direction; Oct 31, a player: a late joiner's
    # platform sat at its start, then jumped when the next run went back)
    names = {b"\x98" + bytes([len(n)]) + n.encode() for n in (DATA.get(str(map_id)) or {}).get("catch_up", [])}
    return [p for p in sent if _key(p) in keep or _key(p) in names]


_CYCLED: dict = {}


def cycled_anims(map_id) -> set:
    """The run_ani_ / fin_ani_ events (by _key) a map's tape plays again and again, Station's and Bio Lab's trains,
    whose animation isn't on its "catch_up" list. Their latest start and finish are a run that is over, not a pose:
    a late joiner given both had the train drive in, then vanish when the finish came right after it (Nov 22, Station). The tape's next run brings the train as it does for everyone."""
    key = str(map_id)
    if key in _CYCLED:
        return _CYCLED[key]
    tape = DATA.get(key) or {}
    out = set()
    if tape.get("period"):
        keep = set()
        for n in tape.get("catch_up") or []:
            for pre in ("run_ani_", "fin_ani_"):
                if n.startswith(pre):
                    keep.add(n[len(pre):])
        counts: dict = {}
        for _t, h in tape.get("events") or []:
            try:
                p = bytes.fromhex(h)
            except ValueError:
                continue
            if p[:1] == b"\x98" and len(p) > 2:
                counts[p[:2 + p[1]]] = counts.get(p[:2 + p[1]], 0) + 1
        for k, n in counts.items():
            name = k[2:].decode("latin1")
            for pre in ("run_ani_", "fin_ani_"):
                if n >= 2 and name.startswith(pre) and name[len(pre):] not in keep:
                    out.add(k)
    _CYCLED[key] = out
    return out


# A train or rocket under way for a late joiner, as the official servers told it (Dec 22): the join state CA, sent to every joiner on every
# map, names each running animation with the object it plays on and its place in it, so the joiner's game goes on from there (Titan's
# rocket at 1671.6, Bio Lab's train at 1120.4, Station's at 119.3 and 78.3 in six recordings). A run_ani_ event always starts at 0: a
# joiner given it saw the train come in anew, as much too late as the run was old, and one given nothing saw none until the next.
# [object, slot, track units a second]: from those recordings (the units over the time since the run's start; Station's train plays at
# 17.5). Match setting "join_runs" (off unless set).
JOIN_RUNS = {
    "1001": {"run_ani_t_m01ma1": ["c0a6110b22490893", 0, 30.0]},
    "1015": {"run_ani_train_anima1": ["00b069648300d184", 0, 30.0]},
    "1024": {"run_ani_train_anima1": ["00b069648300d184", 0, 17.5], "run_ani_train_ani2ma2": ["00c069648300d184", 0, 17.5]},
}


def running(map_id, now: float | None = None) -> list:
    """[(run_ani_ name, s since it began)] of the JOIN_RUNS under way. A finish at its own start is the run before (Titan)."""
    want = JOIN_RUNS.get(str(map_id))
    if not want or _S.get("map") != map_id or _S.get("start") is None:
        return []
    el = (time.monotonic() if now is None else now) - _S["start"]
    began, ended = {}, {}
    for i in range(min(_S["next"], len(_S["times"])) - 1, -1, -1):
        p = _S["msgs"][i][0]
        if p[:1] != b"\x98":
            continue
        name = p[2:2 + p[1]].decode("latin-1")
        run = "run_ani_" + name[8:]
        if run not in want or run in began:
            continue
        if name.startswith("fin_ani_"):
            ended.setdefault(run, _S["times"][i])
        elif name == run:
            began[run] = _S["times"][i]
            if len(began) == len(want):
                break
    return [(n, el - t) for n, t in began.items() if el >= t and ended.get(n, -1.0) <= t + 0.05]


def join_runs(map_id, now: float | None = None) -> bytes:
    """The CA with the runs under way (b"" for none): only its first section, so it touches nothing else."""
    rows = []
    for name, age in running(map_id, now):
        key, slot, rate = JOIN_RUNS[str(map_id)][name]
        rows.append(bytes.fromhex(key) + struct.pack("<I", slot) + bytes([len(name)]) + name.encode() + b"\x01"
                    + struct.pack("<f", age * rate) + b"\x00")
    return b"\xca" + struct.pack("<H", len(rows)) + b"".join(rows) + bytes(4) if rows else b""


def is_join_run(map_id, p: bytes) -> bool:
    """A start or finish of one of the JOIN_RUNS."""
    return (p[:1] == b"\x98" and len(p) > 2 and p[2:10] in (b"run_ani_", b"fin_ani_")
            and "run_ani_" + p[10:2 + p[1]].decode("latin-1") in JOIN_RUNS.get(str(map_id), {}))


def _timed(p: bytes) -> bool:
    if p[:1] != b"\x98" or len(p) < 2:
        return False
    n = p[1]
    name = p[2:2 + n]
    return ((name.startswith(b"fin_") or name.startswith(b"run_ani_"))
            and len(p) >= 2 + n + TIME_AT + 4)


def _time_of(p: bytes) -> int:
    return struct.unpack_from("<I", p, 2 + p[1] + TIME_AT)[0]


def schedule_for(map_id) -> tuple[list, list]:
    """(seconds from the round start, (payload, ms the tape has been moved
    on by)) of everything the map plays."""
    tape = DATA.get(str(map_id))
    if not tape or not tape.get("events"):
        return [], []
    evs = [(t / 1000.0, bytes.fromhex(h)) for t, h in tape["events"]]
    period = (tape.get("period") or 0) / 1000.0
    end = max(tape.get("end", 0) / 1000.0, evs[-1][0])
    out = [(t, (p, 0)) for t, p in evs]
    if period >= 5.0:
        # past the tape: its last cycle again, and again
        last = [(t, p) for t, p in evs if t >= end - period]
        if not last and tape.get("loop_tail"):
            # the recording went on quietly past its last cycle (Dam: cranes
            # every 22 s until 516 s, the replay to 548 s): repeat the last
            # cycle of events instead, from right after it. Only where the
            # tape says so: Outpost's bombardment, for one, is a one-off in
            # the first four minutes.
            end = evs[-1][0] + 0.001
            last = [(t, p) for t, p in evs if t > end - period]
        if last and tape.get("loop_cycles") == 2 and end - 2 * period >= evs[0][0]:
            # two cycles, not one (Oct 31: Dam's floating
            # platforms jumped back to their start): a crane run carries its
            # direction (body+21: 1 out, 0 back, alternating every 22 s in
            # every official round), so repeating one cycle sent the same
            # direction each time and the game snapped the platform back
            start2 = end - 2 * period
            last = [(t, p) for t, p in evs if start2 < t <= end] if not tape.get("loop_tail") else \
                [(t, p) for t, p in evs if t > end - 2 * period]
            period = 2 * period
        k = 1
        while last and end + (k - 1) * period < MAX_SECONDS:
            out.extend((t + k * period, (p, int(k * period * 1000))) for t, p in last)
            k += 1
    out.sort(key=lambda e: e[0])
    return [t for t, _m in out], [m for _t, m in out]


def clock_base(map_id):
    """The recording's game clock at its round start (ms), from the tape's
    timed events (their time is about when they were sent), or None."""
    tape = DATA.get(str(map_id))
    if not tape:
        return None
    vals = []
    for t, h in tape.get("events", []):
        p = bytes.fromhex(h)
        if _timed(p) and _time_of(p):
            vals.append(_time_of(p) - t)
    return int(statistics.median(vals)) if vals else None


def start(map_id, at: float) -> None:
    """The round went live at monotonic time `at`."""
    if _S.get("map") != map_id:
        reset(map_id)
    if _S["start"] is not None:
        return
    times, msgs = schedule_for(map_id)
    _S.update({"start": at, "times": times, "msgs": msgs, "next": 0, "base": clock_base(map_id)})


def restart(map_id, at: float, rows=()) -> bool:
    """A new round whose map starts over at `at` ("round_map_restart", map_triggers.RUNS_ON): the script from its beginning.
    rows: that round's start batch, whose events don't go out a second time. Returns whether the map has a script."""
    if one_off(map_id) or not (DATA.get(str(map_id)) or {}).get("events"):
        return False
    times, msgs = schedule_for(map_id)
    out = {_key(p) for p in rows if p[:1] in (b"\x98", b"\xc4")}
    keep = once_keys(map_id)
    sent, left = {}, []
    for t, m in zip(times, msgs):
        if t < 1.0 and _key(m[0]) in out:
            if _key(m[0]) in keep:
                sent[_key(m[0])] = m[0]          # (history() has it for a later joiner)
        else:
            left.append((t, m))
    _S.update({"map": map_id, "start": at, "times": [t for t, _m in left], "msgs": [m for _t, m in left], "next": 0,
               "base": clock_base(map_id), "sent": sent})
    return True


def bring_forward(map_id, now: float | None = None) -> int:
    """Play the map's next scripted events now (and the rest as far behind
    them as on the tape): Riverside's bridge for a test without waiting for
    BRIDGE_AT_S (!bridge). Returns how many events were moved."""
    if _S.get("map") != map_id or _S.get("start") is None:
        return 0
    now = time.monotonic() if now is None else now
    i = _S["next"]
    times = _S["times"]
    if i >= len(times):
        return 0
    shift = times[i] - (now - _S["start"])
    if shift <= 0:
        return 0
    for j in range(i, len(times)):
        times[j] -= shift
    return len(times) - i


def _on_our_clock(p: bytes, shift_ms: int, live_ms) -> bytes:
    t = _time_of(p)
    if not t or _S.get("base") is None or live_ms is None:
        return p
    off = 2 + p[1] + TIME_AT
    t = (t - _S["base"] + shift_ms + int(live_ms)) & 0xFFFFFFFF
    return p[:off] + struct.pack("<I", t) + p[off + 4:]


def tick(map_id, live_at, send, now: float | None = None, now_ms=None) -> int:
    """Send what is due. live_at: monotonic time the round started (None
    while it hasn't); send(list) goes to everyone; now_ms() is the server
    game time. Returns how many went."""
    if live_at is None:
        return 0
    now = time.monotonic() if now is None else now
    if now < live_at:
        return 0               # still counting down (the start can still move earlier)
    once = one_off(map_id)
    if _S.get("map") != map_id or _S["start"] is None:
        start(map_id, live_at)
        if now - live_at > LATE_START_SECONDS and not once:
            # first seen well into the round: carry on from here rather than
            # replay what has been (a one-off script plays all of it: what
            # it leaves behind, open gates, lowered bridges, is the point)
            _S["next"] = bisect.bisect_left(_S["times"], now - live_at - 1.0)
    el = now - _S["start"]
    i = _S["next"]
    times = _S["times"]
    if i >= len(times) or times[i] > el:
        return 0
    j = bisect.bisect_right(times, el, lo=i)
    first = i if once else bisect.bisect_left(times, el - CATCH_UP_SECONDS, lo=i, hi=j)
    _S["next"] = j
    live_ms = None
    if now_ms is not None:
        live_ms = now_ms() - el * 1000.0
    out = [(_on_our_clock(p, shift, live_ms) if _timed(p) else p) for p, shift in _S["msgs"][first:j]]
    if out:
        keep = None if once else (set(once_keys(map_id)) | {
            b"\x98" + bytes([len(n)]) + n.encode()
            for n in (DATA.get(str(map_id)) or {}).get("catch_up", [])})
        sent = _S.setdefault("sent", {})
        for p in out:
            k = _key(p)
            if keep is not None and k not in keep:
                continue
            sent.pop(k, None)
            sent[k] = p
        while len(sent) > HISTORY_MAX:
            sent.pop(next(iter(sent)))
        send(out)
    return len(out)
