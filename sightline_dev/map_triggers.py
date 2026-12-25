# SPDX-License-Identifier: AGPL-3.0-only
"""Map objects worked with F: elevators and doors (Island), the turning centre
(Tower), barriers (Cruise), gates (Dam), gondolas (Cloud9), cable cars
(Discovery), buttons (Ironwork).

The client sends ActTrigger 98 <u8 n><name, e.g. input_f_t_elev1><body: u32
player, u64 object, ...>. The official server answered every press with a
chain of 98 trigger events and c4 trigger states to everyone (the map's
trigger script running): which objects move, animations start and finish,
camera shakes, buttons light up. Ours ignored the press, so nothing on the
maps moved (Oct 23 reports: Cruise middle, Island elevator, Tower centre,
Biolab door).

map_triggers.json (tools/map_triggers_from_replays.py) holds each map
trigger's official chain: [ms after the press, payload hex]. A press plays it
to everyone with the presser's id in place of the recorded one. While a chain
plays, more presses of the same trigger are ignored.

Objects that move or animate carry a state from press to press. Every event
body names its object (u64 at +4) and holds that object's state: the game
time of its last change at +17 and a flag at +21 (which end it is at). Events
that start a move or an animation (mov_obj_*, run_ani_*, main_* of the same
object...) carry the state from before; a finish (fin_mov_*, fin_ani_*, or a
move that ends at once) carries the new one: now, the flag flipped. The game
waits for its clock to reach a move's time, so a time from the recording's
clock left Cloud 9's gondola standing (Oct 23).
A gondola chain has no finish event; its move ends with the chain. Presses
of any button of an object that is still moving are ignored (the official
is_playing_animation check), so its two ends can't send it both ways.

Doors that open when someone walks up to them (Biolab t_d1 / t_d3, Ironwork
iw_dr_01..06) have no press: the official server sent 98 <door>_enter when the
first character walked into the door's trigger volume and <door>_leave when
the last one walked out, the two strictly alternating (1,663 of 1,663 in the
replays). map_zones.json (tools/map_zones_from_replays.py) holds each door's
box and payloads; zones_tick() checks everyone's position against them. The
event body carries the door's state like a fin_ event (game time at +17, flag
at +21): the time of the door's last event and a flag that flips each time,
except that an event followed by the next one within 0.3 s leaves no mark
(official: 144 of 144 such pairs, none at 0.4 s or more).

Game times go out in server time; login_flow._event_restamp moves them onto
each recipient's clock.
"""
from __future__ import annotations

import json
import os
import struct
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
PATH = os.path.join(HERE, "map_triggers.json")
ZONES_PATH = os.path.join(HERE, "map_zones.json")
TIME_AT, FLAG_AT = 17, 21          # in a fin_/run_ani_ event's body
BUSY_MARGIN_SECONDS = 0.3
ZONE_COMMIT_SECONDS = 0.3          # a door event followed sooner by the next one leaves no mark
ZONE_LEAVE_MARGIN = 15             # cm: a character inside has to get this far out to leave
ZONE_TICK_SECONDS = 0.05


def _load(path):
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {}


DATA = _load(PATH)

# Buttons nobody pressed in the official recordings, so no chain was
# recorded for them, made from a twin whose trigger script (the map's .trg)
# is the same but for the button itself. Cruise's bar1_2f, the upper-deck
# button of the centre bar: cruise.trg runs main_t_bar1_2f -> main_t_2f, the
# same as bar2_2f and bar3_2f but for its own on_off / act_trg events and its
# object (t_barN_2f = 40c19 15b / 15c / 15d). Without it, F did nothing up
# there (Oct 27). name -> (twin, twin's name part, ours, twin's
# object bytes, ours).
MIRRORED = {
    "1020": {"input_f_t_bar1_2f": ("input_f_t_bar2_2f", "t_bar2_2f", "t_bar1_2f",
                                   "40c1915c", "40c1915b")},
}


def _mirror(data: dict) -> None:
    for mp, rows in MIRRORED.items():
        trs = data.get(mp)
        if not trs:
            continue
        for name, (twin, old, new, old_obj, new_obj) in rows.items():
            if name in trs or twin not in trs:
                continue
            ob, nb = bytes.fromhex(old_obj), bytes.fromhex(new_obj)
            events, own = [], False
            for ms, h in trs[twin].get("events", []):
                p = bytes.fromhex(h)
                if p[:1] == b"\x98" and len(p) > 2:
                    n = p[1]
                    ev = p[2:2 + n].decode("latin1")
                    own = old in ev
                    if own:
                        ev = ev.replace(old, new)
                        body = p[2 + n:].replace(ob, nb)
                        p = b"\x98" + bytes([len(ev)]) + ev.encode("latin1") + body
                elif p[:1] == b"\xc4" and own:
                    p = p.replace(ob, nb)     # the pressed button's own state, right after its events
                    own = False
                else:
                    own = False
                events.append([ms, p.hex()])
            trs[name] = dict(trs[twin], events=events, mirrored_from=twin)


_mirror(DATA)
ZONES = _load(ZONES_PATH)
# The chain a map's start trigger ran by itself when a round went live
# (tools/map_round_start_from_replays.py). Cruise: the centre bar comes down
# from the upper deck and ends at state (now, 1). Without it the server's
# state stayed (0, 0) while the game had the bar down, so the first press
# put it back up and brought it down again, and then its buttons stopped
# answering (Oct 25).
ROUND_START_PATH = os.path.join(HERE, "map_round_start.json")
ROUND_START = _load(ROUND_START_PATH).get("maps", {})
ROUND_START_NAME = "input_round_start"
ROUND_START_LATE_SECONDS = 15.0    # first seen later in the round (a deploy): leave it

from . import matchstate as _matchstate

# kept across a reload of the server code (a deploy mid-match used to reset
# every door and elevator)
_S: dict = _matchstate.__dict__.setdefault(
    "MAP_TRIGGERS_STATE", {"map": None, "busy": {}, "obj": {}, "zones": {}, "zone_t": 0.0})
_S.setdefault("obj", {})
_S.setdefault("gen", 0)
_S.setdefault("running", {})
# presses arrive on connection threads and the UDP thread; chain events run
# from the timer threads
_LOCK = _matchstate.__dict__.setdefault("MAP_TRIGGERS_LOCK", threading.RLock())
_PLANS: dict = {}       # (map, trigger) -> _plan()
_STATEFUL: dict = {}    # map -> objects that keep a state


def reset(map_id=None, keep_doors: bool = False) -> None:
    """A new match or round (the map's objects start over, as on the
    official servers: the first press of every round carries (0, 0)).
    Chain events still scheduled from before are dropped.

    keep_doors (a mode's next round on the same map: scp / snd): the
    walk-up doors keep who is in them and their state. The game doesn't
    close a door between rounds; a door someone stood in when the round
    ended stayed open on every screen into the next round, because the
    server had forgotten its occupant and never sent the _leave (Nov 10). Kept, the next tick
    finds everyone at their new spawn and sends it. The official server's
    door events alternate enter / leave strictly, rounds included (33
    recordings on Bio Lab and Ironwork, 13 of them Secure Point or S&D: no
    repeat in 4,960 events)."""
    with _LOCK:
        doors = _S.get("zones", {}) if keep_doors and _S.get("map") == map_id else {}
        _S["map"] = map_id
        _S["busy"] = {}
        _S["busy_obj"] = {}
        _S["obj"] = {}
        _S["zones"] = doors
        _S["zone_t"] = 0.0
        _S["running"] = {}
        _S["started"] = {}
        _S["move_at"] = {}
        _S["move_n"] = {}
        _S["gen"] = _S.get("gen", 0) + 1


# A round mode's next round (Dec 23; 32 official Search and Destroy / Secure Point recordings on 17 maps, the game's program
# and the maps' own files). Every map starts over: the game puts each moved part back, stops it and sets its state to 0
# (0x14024b7f0 on the c5 after 3b 0b), and the server's script begins again with that round's start batch (Dam's platforms
# 10.0 s, Station's trains 7.0 s, Ironwork's cranes 0 s into every round). Not on four maps, whose files say
# init_trigger_restart_round = "false": Titan's missile, Oceanfront's ship, Outpost's storm and Bio Lab's train run on
# "whatever the rounds do", nothing is put back there and the round's batch starts nothing.
# Match setting "round_map_restart" (off unless set): login_flow.map_new_round.
RUNS_ON = frozenset(("1001", "1007", "1011", "1015"))


def round_begins(at: float) -> None:
    """The map starts over with a round that began at `at` (monotonic), right after reset()."""
    with _LOCK:
        _S["round_at"] = (_S.get("gen"), at)


def round_at():
    """When the round's map began (monotonic s), None in a match's first round."""
    got = _S.get("round_at")
    return got[1] if got and got[0] == _S.get("gen") else None


_C4_OBJECTS: dict = {}    # map -> object ids of the TriggerObject c4 states its chains set


def c4_objects(map_id) -> frozenset:
    """The trigger objects whose state (c4: which buttons can be pressed)
    the map's F chains set, e.g. Dam's four gate buttons: raising a gate
    switches its raise button off and its lower button on."""
    key = str(map_id)
    if key not in _C4_OBJECTS:
        out = set()
        for tpl in (DATA.get(key) or {}).values():
            for _t, h in tpl.get("events", []):
                if h[:2].lower() == "c4" and len(h) >= 18:
                    out.add(bytes.fromhex(h[2:18]))
        _C4_OBJECTS[key] = frozenset(out)
    return _C4_OBJECTS[key]


def timed(name: bytes) -> bool:
    """Whether a 98 event of this name carries a game time at body+17."""
    return (name.startswith(b"fin_") or name.startswith(b"run_ani_") or name.startswith(b"mov_obj_")
            or name.endswith(b"_enter") or name.endswith(b"_leave") or name in STATEFUL_NAMES)


def _split(payload: bytes):
    n = payload[1]
    return payload[2:2 + n].decode("latin1", "replace"), payload[2 + n:]


def _key(name: str) -> str:
    """fin_ani_tr_ani_01ma1 / run_ani_tr_ani_01ma1 -> ani_tr_ani_01ma1."""
    return name.split("_", 1)[1] if "_" in name else name


MOVERS = ("mov_obj_", "fin_mov_", "run_ani_", "fin_ani_")
NOW_TOLERANCE_MS = 150      # a recorded time this close to the recording's "now" is a change


def _obj_of(p: bytes):
    """(name, object id, time, flag) of a 98 event, or None."""
    if p[0] != 0x98 or len(p) < 2:
        return None
    name, body = _split(p)
    if len(body) <= FLAG_AT:
        return None
    return name, body[4:12], struct.unpack_from("<I", body, TIME_AT)[0], body[FLAG_AT]


def _stateful_objects(triggers: dict) -> set:
    """Objects of a map that keep a state: they move or animate, or their
    events carry a time anywhere in the map's chains."""
    out = set()
    for tpl in triggers.values():
        for _t, h in tpl.get("events", []):
            e = _obj_of(bytes.fromhex(h))
            if e is None:
                continue
            name, obj, t, flag = e
            if name.startswith(MOVERS) or t or flag:
                out.add(obj)
    out.discard(bytes(8))
    return out


def _plan(map_id, name: str):
    """Per event of a chain: None (no state) or (object, kind) with kind
    "prev" (carries the state from before), "new" (a change: now, flag
    flipped when the recording flipped it) or "same" (the state just set);
    plus the objects whose move ends with the chain."""
    key = (str(map_id), name)
    if key in _PLANS:
        return _PLANS[key]
    triggers = DATA.get(str(map_id)) or {}
    stateful = _STATEFUL.setdefault(str(map_id), _stateful_objects(triggers))
    events = (chain_for(map_id, name) or {}).get("events", [])
    decoded = [(t, _obj_of(bytes.fromhex(h))) for t, h in events]
    # the recording's game clock at the press: fin_ events carry "now"
    fins = sorted(e[2] - t for t, e in decoded
                  if e is not None and e[1] in stateful and e[0].startswith("fin_") and e[2])
    base = fins[len(fins) // 2] if fins else None
    plan, last, moved, changed, movers, start_at, fin_at = [], {}, set(), set(), set(), {}, {}
    for t, e in decoded:
        if e is None or e[1] not in stateful:
            plan.append(None)
            continue
        ename, obj, rt, rf = e
        if ename.startswith("mov_obj_"):
            moved.add(obj)
        if ename.startswith(("mov_obj_", "run_ani_")):
            movers.add(obj)
            start_at.setdefault(obj, t)
        elif ename.startswith("fin_") and obj in start_at:
            fin_at.setdefault(obj, t)
        prev = last.get(obj)
        is_now = base is not None and rt and abs(rt - (base + t)) <= NOW_TOLERANCE_MS
        if prev is not None and (rt, rf) == prev[0]:
            kind = prev[1] if prev[1] != "new" else "same"
            plan.append((obj, kind, False))
        elif is_now or (ename.startswith("fin_") and prev is not None):
            flip = prev is None or rf != prev[0][1]
            plan.append((obj, "new", flip))
            changed.add(obj)
            last[obj] = ((rt, rf), "new")
            continue
        else:
            plan.append((obj, "prev", False))
            kind = "prev"
        last[obj] = ((rt, rf), kind)
    ends = sorted(moved - changed)
    chain_end = events[-1][0] if events else 0
    # how long each moving object is busy: from its start to its finish, or
    # the whole chain for a move that ends with it (Cloud 9's gondola). An
    # animation that starts and finishes at once (Dam's crane switches)
    # blocks nothing.
    span = {}
    for o in movers:
        if o in ends:
            span[o] = (start_at[o], chain_end)
        elif o in fin_at and fin_at[o] > start_at[o]:
            span[o] = (start_at[o], fin_at[o])
    out = (plan, ends, span)
    _PLANS[key] = out
    return out


def _with_state(p: bytes, step, now_ms) -> bytes:
    """The event with its object's live state (see the module notes)."""
    if step is None:
        return p
    obj, kind, flip = step
    with _LOCK:
        st = _S["obj"].get(obj, (0, 0))
        if kind == "new":
            st = (now_ms() & 0xFFFFFFFF, (1 - st[1]) if flip else st[1])
            _S["obj"][obj] = st
    name, body = _split(p)
    b = bytearray(body)
    struct.pack_into("<I", b, TIME_AT, st[0])
    b[FLAG_AT] = st[1] & 0xFF
    return p[:2 + len(name)] + bytes(b)


def _move_ends(objs, now_ms) -> None:
    with _LOCK:
        for obj in objs:
            st = _S["obj"].get(obj, (0, 0))
            _S["obj"][obj] = (now_ms() & 0xFFFFFFFF, 1 - st[1] if st[1] in (0, 1) else 0)


def _live(token) -> bool:
    """Whether a press's chain still runs: not from before a reset, and not
    superseded by a later press of a button of the same objects."""
    gen, name, n = token
    return _S.get("gen") == gen and _S["running"].get(name, (None,))[0] == n


def object_state(map_id, obj: bytes, now: float | None = None):
    """(flag, moving) of an object the map's chains move: the flag its last
    finished move left (None while nothing has moved it this match or
    round) and whether a move of it is running now."""
    now = time.monotonic() if now is None else now
    with _LOCK:
        if _S.get("map") != map_id:
            return None, False
        st = _S["obj"].get(obj)
        moving = _S.get("busy_obj", {}).get(obj, 0.0) > now
    return (st[1] if st else None), moving


def object_move(map_id, obj: bytes):
    """(moves, start) of an object presses moved this match or round: how many moves it has made (each from where
    the last left it: a press while it moves starts nothing) and when the latest starts (monotonic s); None if no
    press moved it. (Dec 18: where a cable car or gondola is, hazards.car_position. Not the object's state flag: that
    changes twice a move, as its mov_obj and its fin_mov go out.)"""
    with _LOCK:
        if str(_S.get("map")) != str(map_id):        # (the server's presses give the map id as a number)
            return None
        at = (_S.get("move_at") or {}).get(obj)
        if at is None:
            return None
        return int((_S.get("move_n") or {}).get(obj, 0)), at


def chain_for(map_id, name: str):
    if name == ROUND_START_NAME:
        return ROUND_START.get(str(map_id))
    tpl = (DATA.get(str(map_id)) or {}).get(name)
    spec = LOOPS.get(str(map_id))
    if tpl and spec:
        # without the loop's own moves (LOOPS): a recording caught them
        key = ("chain", str(map_id), name)
        if key not in _PLANS:
            def looped(h):
                p = bytes.fromhex(h)
                return p[:1] == b"\x98" and spec["match"] in _split(p)[0]
            _PLANS[key] = dict(tpl, events=[e for e in tpl.get("events", []) if not looped(e[1])])
        return _PLANS[key]
    return tpl


# Objects the map's own start trigger keeps moving all match (Oct 26).
# Ironwork's two cranes (crane1 / crane2, wp_ani1_1 / wp_ani2_1 in
# ironwork.trg: main_start_trg -> main_wp_ani*_1 -> a 20 s move_to_object
# between their two end points, round and round). Official (11 Ironwork
# replays, 275 moves each): every 20.05 s from the round start the server
# sent mov_obj / on_off / main / fin_mov for both, carrying the new state
# (game time now, the flag flipped; the first move flag 1). Ours never ran
# them: the cranes only moved when a button press replayed the crane events
# its recording happened to hold (at 27 ms or 6.8 s), with a stale state.
LOOPS = {
    "1008": {"period_ms": 20050, "match": "wp_ani"},
}


def _loop_events(map_id) -> list:
    """The loop's event payloads (from the map's recorded button chains)."""
    spec = LOOPS.get(str(map_id))
    if not spec:
        return []
    key = ("loop", str(map_id))
    if key in _PLANS:
        return _PLANS[key]
    seen, out = set(), []
    for tpl in (DATA.get(str(map_id)) or {}).values():
        for _ms, h in tpl.get("events", []):
            p = bytes.fromhex(h)
            if p[:1] != b"\x98":
                continue
            name, _body = _split(p)
            if spec["match"] in name and name not in seen:
                seen.add(name)
                out.append(p)
    order = ("mov_obj_", "on_off_", "main_", "fin_mov_")
    out.sort(key=lambda p: (_split(p)[0].split("wp_ani")[-1][:1],
                            next((i for i, o in enumerate(order) if _split(p)[0].startswith(o)), 9)))
    _PLANS[key] = out
    return out


def loop_tick(map_id, live_at, send, now_ms, now: float | None = None, from_batch: bool = False) -> int:
    """The map's endless moves (LOOPS), from the round start. Returns how
    many cycles went out now. from_batch ("round_map_restart"): the round's start batch has the first move (state 0), the
    next comes a period later with state 1, as in 4 of 4 official rounds seen from their start; without it the first goes
    out twice, the second time with state 1, and the cranes are one move behind for the whole match."""
    spec = LOOPS.get(str(map_id))
    if not spec or live_at is None:
        return 0
    now = time.monotonic() if now is None else now
    if now < live_at:
        return 0
    if _S.get("map") != map_id:
        reset(map_id)
    events = _loop_events(map_id)
    if not events:
        return 0
    due = int((now - live_at) * 1000 // spec["period_ms"]) + (0 if from_batch else 1)      # cycles due by now
    with _LOCK:
        done = _S.get("loop_n", 0) if _S.get("loop_gen") == _S["gen"] else 0
        if _S.get("loop_gen") != _S["gen"]:
            _S["loop_gen"], _S["loop_n"] = _S["gen"], 0
        if due <= done:
            return 0
        _S["loop_n"] = due
        flag = due % 2                       # the first cycle flag 1, then 0, 1, ...
    stamp = now_ms() & 0xFFFFFFFF
    msgs = []
    for p in events:
        name, body = _split(p)
        b = bytearray(body)
        if len(b) > FLAG_AT:
            struct.pack_into("<I", b, TIME_AT, stamp)
            b[FLAG_AT] = flag
        msgs.append(p[:2 + len(name)] + bytes(b))
    send(msgs)
    return 1


def round_tick(map_id, live_at, schedule, send, now_ms, now: float | None = None, from_batch: bool = False) -> bool:
    """Once a round is live: the map's start chain, once per round (a reset
    starts a new one), and its endless moves (LOOPS). Returns whether the
    start chain went out now."""
    try:
        loop_tick(map_id, live_at, send, now_ms, now, from_batch)
    except Exception:
        pass
    if live_at is None or str(map_id) not in ROUND_START:
        return False
    now = time.monotonic() if now is None else now
    if now < live_at:
        return False
    if _S.get("map") != map_id:
        reset(map_id)
    with _LOCK:
        if _S.get("start_gen") == _S["gen"]:
            return False
        _S["start_gen"] = _S["gen"]
    if now - live_at > ROUND_START_LATE_SECONDS:
        return False
    name = ROUND_START_NAME.encode()
    return on_press(map_id, b"\x98" + bytes([len(name)]) + name + bytes(4), schedule, send, now_ms, now)


def round_restart(map_id, sent, schedule, send, now_ms, now: float | None = None) -> bool:
    """A mode's next round (Secure Point, Search and Destroy), right after
    reset(): the round's recorded between-rounds messages (sent) start the
    map's start chain (Cruise: run_ani_bar_movema1 .. main_start_trg, the
    bar coming down), and this plays the rest of it as the official server
    did: the bar's fin_ (now, 1) 7.9 s later and its buttons lit again.
    round_tick only ran it in the first round, so from the second one the
    game had the bar down while ours had it up, both for the bots' eyes
    (they shot through it, and not into it) and for the buttons (Nov 1). Returns whether it went out."""
    if str(map_id) not in ROUND_START:
        return False
    tpl = chain_for(map_id, ROUND_START_NAME) or {}
    names, raw = set(), set()
    for p in sent:
        if p[:1] == b"\x98" and len(p) > 2:
            names.add(_split(p)[0])
        else:
            raw.add(bytes(p))
    starts = {_split(bytes.fromhex(h))[0] for _t, h in tpl.get("events", [])
              if h[:2].lower() == "98" and _split(bytes.fromhex(h))[0].startswith(("run_ani_", "mov_obj_"))}
    if not starts or not (starts & names):
        return False              # these rows don't start it: nothing moves
    if _S.get("map") != map_id:
        reset(map_id)
    with _LOCK:
        _S["start_gen"] = _S["gen"]          # round_tick: this round's chain is out

    def already(p: bytes) -> bool:
        if p[:1] == b"\x98" and len(p) > 2:
            return _split(p)[0] in names
        return bytes(p) in raw
    name = ROUND_START_NAME.encode()
    return on_press(map_id, b"\x98" + bytes([len(name)]) + name + bytes(4), schedule, send, now_ms, now,
                    skip=already)


def on_press(map_id, payload: bytes, schedule, send, now_ms, now: float | None = None,
             skip=None) -> bool:
    """Handle a client 98. schedule(due_monotonic, fn) runs fn later, send(list)
    goes to everyone in the match, now_ms() is the server game time. Returns
    whether the press was a known map trigger. skip(payload): events that
    already went out (round_restart), kept for the state only."""
    if len(payload) < 3 or payload[0] != 0x98:
        return False
    name, body = _split(payload)
    if not name.startswith("input_"):
        return False
    tpl = chain_for(map_id, name)
    if not tpl or not tpl.get("events"):
        return False
    now = time.monotonic() if now is None else now
    if _S.get("map") != map_id:
        reset(map_id)
    plan, ends, movers = _plan(map_id, name)
    events = tpl["events"]
    with _LOCK:
        busy = _S.setdefault("busy_obj", {})
        if _S["busy"].get(name, 0.0) > now or any(busy.get(o, 0.0) > now for o in movers):
            return True          # still moving (the official is_playing_animation check)
        # pressable again once what it moves has stopped (the button lights
        # up again then), else when the chain has played
        span = max(b for _a, b in movers.values()) if movers else events[-1][0]
        _S["busy"][name] = now + span / 1000.0 + BUSY_MARGIN_SECONDS
        for o, (a, b) in movers.items():     # the other buttons of that elevator or gondola too
            busy[o] = now + b / 1000.0 + BUSY_MARGIN_SECONDS
            _S.setdefault("move_at", {})[o] = now + a / 1000.0     # where its move starts (object_move)
            _S.setdefault("move_n", {})[o] = _S["move_n"].get(o, 0) + 1
        # what is left of an earlier press of this button, or of another
        # button of the same objects (lights, sounds), stops here
        objs = set(movers)
        for other, (_n, its) in list(_S["running"].items()):
            if other == name or objs & its:
                _S["running"].pop(other, None)
        n = _S.setdefault("press_n", 0) + 1
        _S["press_n"] = n
        _S.setdefault("started", {})[name] = now      # elevator_state
        _S["running"][name] = (n, objs)
        token = (_S["gen"], name, n)
    recorded = bytes.fromhex(tpl.get("presser", "00000000"))
    presser = body[:4] if len(body) >= 4 else recorded

    def fire(p, step, quiet=False):
        if _live(token):
            msg = _with_state(p, step, now_ms)
            if not quiet:
                send([msg])

    for (t, h), step in zip(events, plan):
        p = bytes.fromhex(h)
        quiet = bool(skip is not None and skip(p))
        if quiet and (step is None or step[1] != "new"):
            continue                 # out already and changes no state
        if p[0] == 0x98:
            ev_name, ev_body = _split(p)
            if ev_body[:4] == recorded and recorded != b"\0\0\0\0":
                p = p[:2 + len(ev_name)] + presser + ev_body[4:]
        schedule(now + t / 1000.0, lambda p=p, step=step, quiet=quiet: fire(p, step, quiet))
    if ends:
        schedule(now + events[-1][0] / 1000.0,
                 lambda: _move_ends(ends, now_ms) if _S.get("gen") == token[0] else None)
    return True


# Elevators the bots ride (Nov 11, Island). Island's one car: its buttons
# t_elev1 (in the car), t_elev12 / t_elev13 send it up, t_elev2 (in the
# car), t_elev22 / t_elev23 down; every one plays the same chain for its way
# (the car's door closes, the car moves, the other door opens). Up (1,071
# official presses): door1 shuts 22-534 ms, the car rises 307 -> 1001 from
# 776 to 3812 ms, door2 opens 4297-4818 ms; down: door2 shuts 149-667, it
# goes down 917-3950, door1 opens 4433-4950. It starts the match at the
# bottom. Riders (official, 109 rides) stood around (1280, 306, -540) and
# (1280, 1001, -540), came in from +x at the bottom (door1) and went out to
# -x at the top (door2), toward (836, 990, -480). Each way's names: the
# car's button first, then the floor's call button (pressed from where the
# car isn't: t_elev13 at the top floor, ~(900, 900, -600), 275 presses;
# t_elev22 at the bottom, ~(1600, 300, -400), 138).
#
# Station's lift (Nov 14). One car between y 21
# (the lower floor, nav) and 521 (the upper), its floor about x 1420-1640,
# z -60..220 (the official riders: 27 and 530 in their states). Its buttons:
# t_elv3 in the car sends it up (136 presses), t_elv3_1 down (42); at the
# landings, by the door at ~(1800, -100): t_elv2 / t_elv2_1 below (12 / 68),
# t_elv1 / t_elv1_1 above (20 / 17); the plain names run the up chain, the
# _1 names the down chain (riders: 152 up, 53 down). Either way the car
# moves from 2.6 s to 5.55 s after the press (the riders' y, p50; p10-p90
# 2.24-2.75 / 5.49-5.67) and the riders walked out at 5.6 s (p50) to +x,
# where they had come in from; the chain runs on to 8.2 s (its buttons on
# again), so a press before then starts nothing.
ELEVATORS = {
    1014: [{"name": "island", "bottom": [1275.0, 302.0, -535.0], "top": [1270.0, 1001.0, -520.0],
            "bottom_exit": [1435.0, 302.0, -435.0], "top_exit": [836.0, 990.0, -480.0],
            "up": ("input_f_t_elev1", "input_f_t_elev13", "input_f_t_elev12"),
            "down": ("input_f_t_elev2", "input_f_t_elev22", "input_f_t_elev23"),
            "up_ride": (0.776, 3.812), "down_ride": (0.917, 3.950),
            "up_open": 4.82, "down_open": 4.95}],
    1024: [{"name": "station", "bottom": [1550.0, 21.0, 80.0], "top": [1550.0, 521.0, 80.0],
            "bottom_exit": [1760.0, 21.0, 40.0], "top_exit": [1760.0, 521.0, 40.0],
            "up": ("input_f_t_elv3", "input_f_t_elv1", "input_f_t_elv2"),
            "down": ("input_f_t_elv3_1", "input_f_t_elv2_1", "input_f_t_elv1_1"),
            "up_ride": (2.62, 5.54), "down_ride": (2.61, 5.56),
            # out at 6.4 s: at the riders' 5.6 s (p50) the bots walked through
            # doors still opening (Nov 15)
            "up_open": 6.4, "down_open": 6.4}],
}


def elevator_state(map_id, cfg: dict, now: float | None = None) -> dict:
    """Where an elevator's car is: {"level": "bottom" / "top" (where it is,
    or where it is going while it moves), "moving": its chain still running
    (doors included), "t0": when that chain started, "dir": "up" / "down" /
    None}. From the presses that started a chain this round (a press while
    it runs starts nothing)."""
    now = time.monotonic() if now is None else now
    with _LOCK:
        started = dict(_S.get("started") or {}) if _S.get("map") == map_id else {}
    best = None
    for way in ("up", "down"):
        for name in cfg.get(way, ()):
            t = started.get(name)
            if t is not None and (best is None or t > best[1]):
                best = (way, t)
    if best is None:
        return {"level": "bottom", "moving": False, "t0": None, "dir": None}
    way, t0 = best
    return {"level": "top" if way == "up" else "bottom",
            "moving": now < t0 + float(cfg[way + "_open"]), "t0": t0, "dir": way}


def zones_tick(map_id, occupants, send, now_ms, now: float | None = None) -> None:
    """Doors that open for whoever walks up. occupants: [(entity, player id,
    (x, y, z))] of everyone alive in the match; send(list) goes to everyone."""
    zones = ZONES.get(str(map_id))
    if not zones:
        return
    now = time.monotonic() if now is None else now
    if _S.get("map") != map_id:
        reset(map_id)
    if now - _S["zone_t"] < ZONE_TICK_SECONDS:
        return
    _S["zone_t"] = now
    out = []
    for door, z in zones.items():
        st = _S["zones"].setdefault(door, {"in": {}, "state": (0, 0), "last": None})
        x0, x1, y0, y1, z0, z1 = z["box"]
        inside = {}
        for ent, pid, pos in occupants:
            if pid is None or pos is None:
                continue
            m = ZONE_LEAVE_MARGIN if ent in st["in"] else 0
            if (x0 - m <= pos[0] <= x1 + m and y0 - m <= pos[1] <= y1 + m
                    and z0 - m <= pos[2] <= z1 + m):
                inside[ent] = pid
        was = st["in"]
        if inside and not was:
            out.append(_zone_event(z["enter"], next(iter(inside.values())), st, now, now_ms))
        elif was and not inside:
            out.append(_zone_event(z["leave"], next(iter(was.values())), st, now, now_ms))
        st["in"] = inside
    if out:
        send(out)


def _zone_event(tpl: str, pid: int, st: dict, now: float, now_ms) -> bytes:
    p = bytes.fromhex(tpl)
    n = p[1]
    body = bytearray(p[2 + n:])
    last = st["last"]
    if last is not None and now - last[0] >= ZONE_COMMIT_SECONDS:
        t_prev, f_prev = st["state"]
        st["state"] = (last[1], 1 - f_prev if f_prev in (0, 1) else 0)
    st["last"] = (now, now_ms() & 0xFFFFFFFF)
    t, flag = st["state"]
    struct.pack_into("<I", body, 0, pid & 0xFFFFFFFF)
    struct.pack_into("<I", body, TIME_AT, t)
    body[FLAG_AT] = flag
    return p[:2 + n] + bytes(body)


def _stateful_names() -> frozenset:
    """Names of the chain events that carry an object's state (their time
    goes onto each player's clock like a fin_ event's)."""
    out = set()
    for triggers in DATA.values():
        objs = _stateful_objects(triggers)
        for tpl in triggers.values():
            for _t, h in tpl.get("events", []):
                e = _obj_of(bytes.fromhex(h))
                if e is not None and e[1] in objs:
                    out.add(e[0].encode("latin1"))
    return frozenset(out)


STATEFUL_NAMES = _stateful_names()
