# SPDX-License-Identifier: AGPL-3.0-only
"""Drones (scorestreaks) in a match: battle points, reserve, call, remove.

Traced in the official Discord replays (04, 22, 28, 44, 49, 53):

  S c9 DronePoint (owner only, about once a second):
       3 x (u16 points, u32 ms charged, u8 used), one per drone slot.
       Points grow with time (gamemode_common.lua: one point every
       drone_timer_decrease_rate_operation = 420 ms for operation drones,
       _attack = 600 ms for attack drones) plus the player's contribution
       points (100 a kill), capped at the drone's callpoint. A used slot is
       "0 0 1"; once all three are used everything starts again from 0
       (drone_cooltime_cycle_limit).
  C d3 <u8 slot>                       ReserveDrone
  S b5 <u32 entity> 07 <u16 gun> ffff + 13 bytes (..01 000000)   to all
       gun = drone_info guninfoindex (9000 = drone tablet)
  S d3 <u32 entity> <u8 slot> <u32 new object id>               owner
  C a2 <u32 object id> + 37 bytes (position, direction)       CallReserveDrone
  S a1 <u16 drone index> <a2 body> + 11 x 00 + f32 hp + u32   CallDrone, to all
  C d1 <u32 object id> ... <3 f32 position> <3 f32 rotation, degrees>
                                                              DroneActive
  S c9 (slot used), d3 <u32 entity> <u8 slot> 00000000        owner
  S b1 03 <u16 drone> <u16 item> <u64 uid> <u32 object> <3 i16 position>
       <3 i16 rotation> <3 u16 direction> <u32 owner> 10 x 00, u32 2,
       u32 ffffffff, u8 0, u8 0, u32 0                         AddFieldObject, to all
       (~28 ms after the d1, with the d1's position and rotation and the
       a2's direction: every one of 400+ official announcements of the
       recording player's own drones)
  C 99 01 <u32 object> <u32 state>  -> S same + u32 0 + u32 time, to all
  C 99 00 <u32 object> <u32 target> -> S the same 10 bytes, to all
  C 8f <u32 object> 03 ...           -> S b8 <u32 object> 03 <f32>  (drone gone)

The drone slots come from the player's loadout (drone items: item_list
type 3, base index = drone_info index).
"""

from __future__ import annotations

import math
import struct
import threading
import time

# drone_info.xml: index -> (guninfoindex, callpoint, hp, attack?, duration ms)
DRONES = {
    1: (9000, 1000, 100, 0, 40000), 2: (9000, 1200, 100, 1, 45000), 3: (9000, 1400, 300, 0, 30000),
    4: (9000, 1600, 300, 0, 30000), 5: (9000, 1200, 100, 0, 40000), 6: (9002, 1800, 100, 1, 10000),
    7: (9000, 1300, 200, 0, 30000), 8: (9111, 1600, 10, 1, 12000), 9: (9000, 1800, 1200, 0, 75000),
    11: (9000, 3600, 1600, 1, 35000), 12: (9000, 4400, 2400, 0, 45000), 13: (9000, 2000, 135, 1, 30000),
    14: (9001, 4400, 1800, 1, 30000), 15: (9000, 2000, 800, 0, 60000), 17: (9105, 1200, 40, 1, 2500),
    19: (9000, 1400, 800, 0, 60000), 20: (9102, 800, 40, 1, 5000), 21: (9001, 2200, 2000, 1, 60000),
    22: (9000, 1400, 600, 0, 60000), 23: (9001, 2000, 9000, 1, 10000), 24: (9103, 800, 40, 0, 30000),
    25: (9001, 2000, 9000, 1, 10000), 26: (9000, 2200, 300, 0, 45000), 28: (9000, 1200, 800, 1, 120000),
    30: (9000, 1300, 200, 1, 30000), 31: (9000, 2000, 600, 1, 45000), 32: (9000, 1300, 400, 1, 45000),
    33: (9001, 2600, 3000, 1, 45000), 34: (9000, 1000, 400, 0, 30000), 35: (9000, 2200, 800, 0, 60000),
    36: (9001, 1600, 800, 1, 60000), 37: (9001, 2200, 1250, 1, 30000), 39: (9000, 100, 150, 1, 9999999),
    40: (9140, 800, 40, 1, 30000), 95: (9000, 2400, 300, 1, 30000), 96: (9000, 1400, 800, 0, 1200000),
    97: (9000, 1400, 800, 0, 1200000), 98: (9000, 1400, 800, 0, 1200000), 99: (9000, 1400, 800, 0, 1200000),
    100: (9000, 2200, 3000, 1, 35000),
}
MS_PER_POINT = {0: 420, 1: 600}     # operation, attack (gamemode_common.lua)
SEND_EVERY = 1.0                    # seconds between DronePoint updates
B5_TAIL = bytes.fromhex("00000000000000000001000000")
FIRST_OBJECT = 0x6000

from . import matchstate

# kept in matchstate so a hot reload in the middle of a match keeps the slots
_KEPT = matchstate.__dict__.setdefault("DRONE_STATE", {
    "lock": threading.RLock(), "players": {}, "objects": {}, "next": [FIRST_OBJECT]})
_lock = _KEPT["lock"]
_P: dict = _KEPT["players"]      # entity -> player drone state
_OBJ: dict = _KEPT["objects"]    # object id -> {"owner", "slot", "drone", "item", "uid"}
_next = _KEPT["next"]
SPEED = matchstate.__dict__.setdefault("DRONE_SPEED", [1.0])   # test knob (match setting)
# A mode's own rates (its gamemode_*.lua drone_timer_decrease_rate_*), set
# for the match by login_flow._drone_join; empty = gamemode_common's.
MS_MODE: dict = matchstate.__dict__.setdefault("DRONE_MS_MODE", {})
# Drones that need no charging in this match (Firefly War with "firefly_ready", set as MS_MODE is): ready from the start
# and again as soon as the one called is gone.
ALWAYS: set = matchstate.__dict__.setdefault("DRONE_ALWAYS", set())
STILL_OUT_S = 5.0         # s past its time that a called drone nobody ended still counts as out


# A custom room's drone and battle point options (Dec 6; read by
# login_flow.room_options from the game's own custom_setting_view lists): "Drone Limit" (None, Offensive Drone,
# Tactical Drone, All: bits 1 = attack drones, 2 = operation drones; drone_info dronetype), "Battle Points
# Distribution Ratio" (x1 .. x5, every kind of point), "Death point penalty" (0 .. 100 % of the points lost at a
# death) and "Head shot Kill Bonus Point" (0 .. 100 more for a headshot kill). Set for the match by
# login_flow._room_respawn_regen_hp; empty = as made.
ROOM: dict = matchstate.__dict__.setdefault("DRONE_ROOM", {})
LIMIT_ATTACK, LIMIT_OPERATION = 1, 2


def set_room(limit: int = 0, rate_pct: int = 100, death_pct: int = 0, headshot: int = 0) -> None:
    ROOM.clear()
    if limit & 3:
        ROOM["limit"] = int(limit) & 3
    if rate_pct and int(rate_pct) != 100:
        ROOM["rate"] = max(1.0, min(5.0, int(rate_pct) / 100.0))
    if 0 < int(death_pct or 0) <= 100:
        ROOM["death"] = int(death_pct) / 100.0
    if 0 < int(headshot or 0) <= 100:
        ROOM["headshot"] = int(headshot)


def restricted(drone: int, limit: int | None = None) -> bool:
    """The room's Drone Limit (or this one) leaves this drone out of the match."""
    lim = int((ROOM.get("limit") if limit is None else limit) or 0)
    if not lim or drone not in DRONES:
        return False
    return bool(lim & (LIMIT_ATTACK if DRONES[drone][3] else LIMIT_OPERATION))


def on_kill(killer: int, victim: int, headshot: bool, score: int = 0, victim_score: int = 0,
            now: float | None = None) -> None:
    """A kill's room rules: the killer's headshot bonus, the victim's death penalty (that share of the points
    charged so far, by time and by score, comes off: the cycle's start moves on, the score counted from moves
    up). Nothing when the room set neither."""
    now = time.monotonic() if now is None else now
    with _lock:
        hs = int(ROOM.get("headshot") or 0)
        st = _P.get(killer)
        if hs and headshot and st is not None and killer != victim:
            # the room's Head shot Kill Bonus Point is a battle point too: times the ratio
            st["bonus"] += int(round(hs * float(ROOM.get("rate") or 1.0))) if ROOM.get("score_scaled") else hs
        cut = float(ROOM.get("death") or 0.0)
        st = _P.get(victim)
        if cut <= 0.0 or st is None:
            return
        st["cycle"] += max(0.0, now - st["cycle"]) * cut
        if st["score0"] is None:
            st["score0"] = victim_score
        gained = max(0, victim_score - st["score0"]) + st["bonus"]
        lost = int(gained * cut)
        take = min(st["bonus"], lost)
        st["bonus"] -= take
        st["score0"] += lost - take


def server_ms() -> int:
    """The match clock every client runs on: milliseconds since the server
    started (+1,000,000), the same in every module and across hot reloads.
    Pingtime AB sets the clients' clocks from it (login_flow.pingtime), so
    every time field we send (KillPlayer, drone states, drops) uses it too."""
    zero = matchstate.__dict__.setdefault("SERVER_CLOCK_ZERO", time.monotonic())
    return int((time.monotonic() - zero) * 1000 + 1_000_000) & 0xFFFFFFFF


def _now_ms() -> int:
    return server_ms()


def reset() -> None:
    with _lock:
        _P.clear()
        _OBJ.clear()


def reset_objects() -> None:
    """A new match: forget drones called in earlier ones."""
    with _lock:
        _OBJ.clear()


# Drone perks (skill_info.xml, starttype Respawn; Oct 29, a player): 86 friends_of_drone ValueRate_Drone
# CallPoint 0.9, Duration 1.1, DroneHP 1.1; 88 fortifying_drones Duration
# 1.5, DroneHP 1.2. The player's game charged their drones to 90% of their
# points and called them ready; ours wanted the full points and turned the
# call down (Oct 29: their Reaper at 4,032-4,159 of 4,400, 147 of their 162
# presses refused; everyone else's went through).
DRONE_PERKS = {86: {"callpoint": 0.9, "duration": 1.1, "hp": 1.1},
               88: {"duration": 1.5, "hp": 1.2}}


def perk_rates(perks) -> dict:
    """The drone rates from a loadout's perks (skill indexes), multiplied."""
    out: dict = {}
    for k in perks or ():
        for name, v in DRONE_PERKS.get(k, {}).items():
            out[name] = out.get(name, 1.0) * v
    return out


def _rate(st, name: str) -> float:
    try:
        return float(((st or {}).get("rates") or {}).get(name, 1.0))
    except (TypeError, ValueError):
        return 1.0


def call_cost(st, drone: int) -> int:
    """Points to call this drone for this player (their perks applied)."""
    return int(DRONES[drone][1] * _rate(st, "callpoint"))


def duration_s(o: dict) -> float:
    """How long a called drone lasts, in seconds (its owner's perks applied)."""
    return DRONES[o["drone"]][4] / 1000.0 * float(o.get("dur_rate", 1.0) or 1.0)


def join(entity: int, refs, now: float | None = None, rates: dict | None = None) -> None:
    """Start a player's drone slots. refs: the loadout's 3 drone refs
    (base index = drone index, item index, uid) or None. rates: their
    drone perks (perk_rates)."""
    now = time.monotonic() if now is None else now
    slots = []
    for r in list(refs or [])[:3]:
        if r and r[0] in DRONES:
            slots.append({"drone": r[0], "item": r[1] or 0, "uid": r[2] or 0})
        else:
            slots.append(None)
    while len(slots) < 3:
        slots.append(None)
    with _lock:
        _P[entity] = {"slots": slots, "used": [False] * 3, "cycle": now, "bonus": 0,
                      "score0": None, "last": 0.0, "pending": {}, "pos": None, "rates": dict(rates or {})}


def refresh(entity: int, refs, rates: dict | None = None) -> bool:
    """The player's drones from the loadout they now play (a class picked
    at a spawn, or the next respawn's): the slots' drones and the perks,
    keeping the cycle, its points and the slots already used. Before, the
    slots stayed the first class's: a player who switched class was checked
    against the wrong drone's cost and charge rate and their calls were
    turned down while their game showed them ready (Oct 29: slot 0
    refused at 66-72% of the server's 1,800, a Gorgon in their game, a Striker
    here). True when something changed."""
    slots = []
    for r in list(refs or [])[:3]:
        if r and r[0] in DRONES:
            slots.append({"drone": r[0], "item": r[1] or 0, "uid": r[2] or 0})
        else:
            slots.append(None)
    while len(slots) < 3:
        slots.append(None)
    with _lock:
        st = _P.get(entity)
        if st is None:
            return False
        new_rates = dict(rates or {})
        if st["slots"] == slots and st.get("rates") == new_rates:
            return False
        st["slots"], st["rates"] = slots, new_rates
        st.pop("granted", None)          # (a picked-up drone goes with the loadout it was put in)
        return True


# A drone given by a pickup (Dec 18: Team Battle Royale's drone boxes). ChangeDroneSlot fc (the game's
# handler 0x140317ba0, game vtable 0x1409dac30 + 0xa0): u16 the drone (drone_info index), u32 the slot (0-2), u16 its
# points (the c9 DronePoint's per-slot value, player +0x94 + slot * 0x18), u8 ready (1 plays "sound/drone/<name>/ready"
# and lights the slot). The game puts that drone in the slot at once. A given slot counts as charged until it is called.
def grant(entity: int, slot: int, drone: int, item: int = 0) -> bool:
    with _lock:
        st = _P.get(entity)
        if st is None or drone not in DRONES or not 0 <= int(slot) < 3:
            return False
        st["slots"][slot] = {"drone": int(drone), "item": int(item or 0), "uid": 0}
        st["used"][slot] = False
        st.setdefault("granted", set()).add(int(slot))
        return True


def free_slot(entity: int):
    """The first of the three slots with no drone in it, or None (match setting "drone_box_free_slot")."""
    with _lock:
        st = _P.get(entity)
        return next((i for i, s in enumerate(st["slots"]) if s is None), None) if st is not None else 0


def slot_msg(entity: int, slot: int, score: int = 0) -> bytes:
    """ChangeDroneSlot fc for the owner: the slot's drone, its points and whether it is ready."""
    with _lock:
        st = _P.get(entity)
        s = st["slots"][slot] if st is not None else None
        if s is None:
            return b"\xfc" + struct.pack("<HIHB", 0, slot, 0, 0)
        pts = points(entity, score)[slot]
        ready = int(not st["used"][slot] and pts >= call_cost(st, s["drone"]))
        return b"\xfc" + struct.pack("<HIHB", s["drone"], slot, min(pts, 0xFFFF), ready)


def rekey(old: int, new: int) -> None:
    """A respawned player's new entity id keeps their drone slots, and the
    drones they own or have hacked (Nov 16, Secure Point: a hacked Hydra couldn't be moved: a hacked drone's side kept the
    hacker's old life, so their F to pick it up again was refused as not
    theirs, and its controller was nobody in the match)."""
    with _lock:
        if old in _P:
            _P[new] = _P.pop(old)
        for o in _OBJ.values():
            if o.get("owner") == old:
                o["owner"] = new
            if o.get("side") == old:
                o["side"] = new


def ready(entity: int, score: int = 0, now: float | None = None) -> list[int]:
    """1 for each slot whose drone can be called right now (charged to its
    callpoint and not used this cycle), else 0."""
    with _lock:
        st = _P.get(entity)
        if st is None:
            return [0, 0, 0]
        pts = points(entity, score, now)
        return [int(s is not None and not st["used"][i] and pts[i] >= call_cost(st, s["drone"]))
                for i, s in enumerate(st["slots"])]


def drone_packet(entity: int, player_id: int, score: int = 0, now: float | None = None) -> bytes:
    """DronePacket d2 (official, to everyone: before each ContributionPoint
    of a kill and after every respawn, 194 TDM replays): u8 0, u32 player
    id, 3 x u8: which of the player's drones are ready to call. In the
    official replays (767, the recording player's own d2 against the c9
    after it) a slot's flag is 1 from the moment its points reach the
    drone's cost until it is called, and 0 again once used. The game lights
    the drone up and plays the "available" radio call from it.

    Ours sent 1 for "a drone of that slot is still out" (a guess): drones
    already used lit up again after every kill, the old drones flashed up
    with the radio call after the cycle started over, and a ready drone was
    marked not ready at the next kill or respawn, so it could not be called
    (Oct 25, a player's three clips)."""
    flags = ready(entity, score, now)
    with _lock:
        st = _P.get(entity)
        if st is not None:
            st["flags_sent"] = list(flags)
    return b"\xd2\x00" + struct.pack("<I", player_id) + bytes(flags)


def ready_update(entity: int, player_id: int, score: int = 0, now: float | None = None):
    """A DronePacket d2 for everyone when a drone has charged by time alone.
    The official server sent one the moment a slot got ready, with no kill
    or respawn around it (2,055 of 7,087 ready flags in 250 replays came on
    their own, e.g. 01.rep d2 00 a9cb1100 010001). Ours only sent d2 at
    kills and respawns, so a drone that filled up while the player wasn't
    killing anything stayed dark and couldn't be called until their next
    kill (Oct 26). None when nothing changed since the last d2."""
    flags = ready(entity, score, now)
    with _lock:
        st = _P.get(entity)
        if st is None or st.get("flags_sent") == flags:
            return None
        if not any(f and not (st.get("flags_sent") or [0, 0, 0])[i] for i, f in enumerate(flags)):
            st["flags_sent"] = list(flags)       # only a drop: the game knows (it called it)
            return None
    return drone_packet(entity, player_id, score, now)


def leave(entity: int) -> None:
    with _lock:
        _P.pop(entity, None)


def forget_above(base: int) -> None:
    """A new match after the ids started over (bots.restart_ids): the last
    match's respawned players' drone state goes, and its drones."""
    with _lock:
        for e in [e for e in _P if isinstance(e, int) and e > base]:
            del _P[e]
        _OBJ.clear()


def fill(entity: int) -> None:
    """Test command (/points in chat): every unused slot full."""
    with _lock:
        st = _P.get(entity)
        if st is not None:
            st["bonus"] += max(DRONES[s["drone"]][1] for s in st["slots"] if s) if any(st["slots"]) else 0
            st["last"] = 0.0


def fill_all(entity: int):
    """"!drones" (Nov 10, the owner): every slot with a drone in it
    ready to call now, the ones already used this cycle too, but not one
    whose drone is still out (a player: several placed drones of one kind at
    once could get out of hand): one of each at a time. Returns the slots
    still out, or None when the player has no drone slots."""
    with _lock:
        st = _P.get(entity)
        if st is None or not any(st["slots"]):
            return None
        out = sorted({o.get("slot") for o in _OBJ.values()
                      if o.get("owner") == entity and o.get("called") and not o.get("plane_of")
                      and o.get("slot") is not None})
        st["used"] = [i in out for i in range(3)]
        st["bonus"] += max(call_cost(st, s["drone"]) for s in st["slots"] if s)
        st["last"] = 0.0
        return out


def cost(drone: int) -> int:
    return DRONES[drone][1]


def _still_out(entity: int, slot: int, now: float) -> bool:
    """The drone called from this slot is still in the match."""
    with _lock:
        return any(o.get("owner") == entity and o.get("slot") == slot and o.get("called") and not o.get("plane_of")
                   and now - o.get("called_at", now) < duration_s(o) + STILL_OUT_S for o in _OBJ.values())


def points(entity: int, score: int = 0, now: float | None = None) -> list[int]:
    """Battle points per slot right now (0 for a used or empty slot)."""
    now = time.monotonic() if now is None else now
    st = _P.get(entity)
    if st is None:
        return [0, 0, 0]
    if st["score0"] is None:
        st["score0"] = score
    gained = max(0, score - st["score0"]) + st["bonus"]
    out = []
    for i, s in enumerate(st["slots"]):
        if s is None or st["used"][i] or restricted(s["drone"]):
            out.append(0)
            continue
        _gun, _callpoint, _hp, attack, _dur = DRONES[s["drone"]]
        callpoint = call_cost(st, s["drone"])
        if i in st.get("granted", ()):
            out.append(int(callpoint))          # a picked-up drone: charged until called (grant)
            continue
        if s["drone"] in ALWAYS:
            out.append(0 if _still_out(entity, i, now) else int(callpoint))
            continue
        timed = (now - st["cycle"]) * 1000.0 * SPEED[0] / (MS_MODE.get(attack) or MS_PER_POINT[attack])
        rate = float(ROOM.get("rate") or 1.0)
        if ROOM.get("score_scaled"):
            # the score and bonuses are times the room's ratio where they are given (bots.point_rate,
            # room_point_rate): only the points over time are multiplied here
            out.append(int(min(callpoint, timed * rate + gained)))
        else:
            out.append(int(min(callpoint, (timed + gained) * rate)))
    return out


def drone_point(entity: int, score: int = 0, now: float | None = None) -> bytes:
    """DronePoint c9 for the owner."""
    now = time.monotonic() if now is None else now
    st = _P[entity]
    pts = points(entity, score, now)
    body = b"\xc9"
    for i, s in enumerate(st["slots"]):
        if st["used"][i] or (s is not None and restricted(s["drone"])):
            body += struct.pack("<HIB", 0, 0, 1)      # (a drone the room's Drone Limit left out shows as used)
        elif s is None:
            body += struct.pack("<HIB", 0, 0, 0)
        else:
            full = pts[i] >= call_cost(st, s["drone"])
            ms = 0 if full else int((now - st["cycle"]) * 1000) & 0xFFFFFFFF
            body += struct.pack("<HIB", pts[i], ms, 0)
    return body


ACTIVE_WAIT = 3.0     # s: a call whose d1 never came gets its slot released anyway


def activated(entity: int, payload: bytes) -> list[bytes]:
    """Client DroneActive d1 <u32 drone> ...: the owner's game has the
    drone; release its slot (messages for the owner). Only the first d1."""
    if len(payload) < 5:
        return []
    obj = struct.unpack_from("<I", payload, 1)[0]
    with _lock:
        o = _OBJ.get(obj)
        if o is None or o.get("owner") != entity:
            return []
        return o.pop("after_active", None) or []


# The carrier call's own echoes go after its d1 (Nov 8: the Orca
# carrier never dropped its Metal Reaper). Official, all 16 carriers called
# by the recording player: the caller's game sends f0 1, f0 0 (the tablet's
# trigger), the a2, then 85 00 1404 (back to slot 0) in one go; the server
# answered a1, the game its d1, then d3 (the slot), f0 1 / f0 0 (14 of 16),
# DronePoints and the 85 echo (16 of 16), so the switch back reached the game
# after its d1 had been answered. Ours echoed the 85 at once, between the a1
# and the game's d1 (and no f0 to the owner, echo_own_actions off), and every
# carrier the owner's game built twice (two d1s) and neither dropped. Here
# the 85 echo waits in the call's after_active (with f0 1 / f0 0 before it)
# and goes after the d3; tick() sends it after ACTIVE_WAIT if no d1 comes.
HELD_ECHO_DRONES = frozenset({23})


def hold_own_echo(entity: int, msgs: list, now: float | None = None) -> bool:
    """The owner's ChangeWeapon echo (msgs) held for their carrier call
    whose d1 hasn't come: True if held (sent after the d3 instead)."""
    now = time.monotonic() if now is None else now
    with _lock:
        for o in _OBJ.values():
            if (o.get("owner") == entity and o.get("drone") in HELD_ECHO_DRONES and o.get("called")
                    and o.get("after_active") and not o.get("echo_held")
                    and now - o.get("called_at", now) < ACTIVE_WAIT):
                ent = struct.pack("<I", entity)
                trigger = [] if o.get("trigger_echoed") else [
                    b"\xf0" + ent + struct.pack("<BI", 1, 0), b"\xf0" + ent + struct.pack("<BI", 0, 0)]
                after = list(o["after_active"])
                k = 1 if after and after[0][:1] == b"\xd3" else next(
                    (i + 1 for i, m in enumerate(after) if m[:1] == b"\xd3"), len(after))
                o["after_active"] = after[:k] + trigger + after[k:] + list(msgs)
                o["echo_held"] = True
                return True
    return False


# The owner's own echoes around a carrier call (Nov 10, a player on the test server
# one server, "It never drops": all three of their Orca calls, built
# twice by their game, a second d1 20 ms after our b1 03, and no drop). The
# game sends the tablet's trigger and the a2 in one go: f3 <me> 03, f0 1,
# f0 0, a2, 85. Ours echoed their f3 03 / f0 1 / f0 0 back at once, before the
# a1 (and f0 1 / f0 0 again after the d3: the trigger twice), and their f3 12
# before their d1. The official batch (01, 09, 16, 17, 24.rep: 21 of 21 own Orca
# calls, one d1 each) had the a1 first, then d3, f3 03, f0 1, f0 0, the
# DronePoints and the 85, and the f3 12 after the b1. Here, while a walker
# is reserved (RESERVE_HOLD) its owner's f0 and f3 03 echoes are held and go
# after the call's d3 instead of a made-up trigger; after the call, every own
# f0 / f3 echo waits for the d1 with the rest. Held ones with no call after
# CARRIER_FIRE_HOLD go out as they were (tick). login_flow:
# "carrier_fire_echo_after_a1" (default on).
RESERVE_HOLD = 20.0
CARRIER_FIRE_HOLD = 0.4


def hold_carrier_echo(entity: int, msg: bytes, now: float | None = None) -> bool:
    """Hold the owner's own f0 / f3 echo (msg) for their carrier call (see
    above): True if held."""
    if len(msg) < 6 or msg[:1] not in (b"\xf0", b"\xf3"):
        return False
    now = time.monotonic() if now is None else now
    with _lock:
        for o in _OBJ.values():
            if o.get("owner") != entity or o.get("plane_of"):
                continue
            if not o.get("called"):
                if (o.get("drone") in CARRIER and now - o.get("reserved_at", -1e9) < RESERVE_HOLD
                        and (msg[:1] == b"\xf0" or msg[5] == 0x03)):
                    o.setdefault("fire_echo", []).append(bytes(msg))
                    o.setdefault("fire_echo_at", now)
                    return True
            elif (o.get("drone") in HELD_ECHO_DRONES and o.get("after_active")
                  and now - o.get("called_at", now) < ACTIVE_WAIT):
                o["after_active"] = list(o["after_active"]) + [bytes(msg)]
                return True
    return False


def release_with_a1(entity: int, obj: int) -> list[bytes]:
    """A carrier call's after-active messages (d3, DronePoints, and the
    tablet's f0 1 / f0 0) for the owner right behind its a1, instead of after
    their game's d1; the owner's 85 echo then goes at once too.

    Nov 9 (m55): in the official recordings these reached the owner in the
    same instant as the a1 (d3 within 0-5 ms of the a1 in 1,600 own calls of
    every drone kind, 18 of 18 Orcas): the client's d1 sits between them in
    the replay only because the game answers the a1 before reading the rest
    of that network read. So the official server sent them with the a1, not
    in answer to the d1 (the reading this file followed on Nov 8)."""
    with _lock:
        o = _OBJ.get(obj)
        if o is None or o.get("owner") != entity or not o.get("after_active"):
            return []
        after = o.pop("after_active")
        o["echo_held"] = True             # nothing to hold the echo for any more
    ent = struct.pack("<I", entity)
    trigger = [] if o.get("trigger_echoed") else [
        b"\xf0" + ent + struct.pack("<BI", 1, 0), b"\xf0" + ent + struct.pack("<BI", 0, 0)]
    k = next((i + 1 for i, m in enumerate(after) if m[:1] == b"\xd3"), 0)
    return after[:k] + trigger + after[k:]


def tick(entity: int, score: int = 0, now: float | None = None) -> list[bytes]:
    """The owner's DronePoint, at most once every SEND_EVERY seconds (and
    the release of a called drone whose d1 never came)."""
    now = time.monotonic() if now is None else now
    with _lock:
        late = []
        for o in _OBJ.values():
            if (o.get("owner") == entity and o.get("after_active")
                    and now - o.get("called_at", now) >= ACTIVE_WAIT):
                late += o.pop("after_active")
            if (o.get("owner") == entity and o.get("fire_echo") and not o.get("called")
                    and now - o.get("fire_echo_at", now) >= CARRIER_FIRE_HOLD):
                late += o.pop("fire_echo")          # no call came after them
                o.pop("fire_echo_at", None)
        st = _P.get(entity)
        if st is not None and st.get("reset_at_drop") and now - st["reset_at_drop"][1] > DROP_WAIT:
            _restart_cycle(st, score, now)       # the carrier never dropped
            st["last"] = 0.0
        if st is None or now - st["last"] < SEND_EVERY:
            return late
        st["last"] = now
        return late + [drone_point(entity, score, now)]


REFUSED_EVERY = 2.0      # s: at most one resync a slot this often (the game repeats d3 while the key is held)


def refused(entity: int, slot: int, player_id: int, score: int = 0, now: float | None = None) -> list[bytes]:
    """The owner's resync after a ReserveDrone d3 we turned down (the slot
    not charged here, or used this cycle). The game had already taken the
    drone in hand ("Deploy L Button") and, with no answer, kept it there for
    good (Oct 26: one player sent d3 01 eleven times in 30 s, none answered). The
    same messages that put a called drone away (call: d2 with the slot not
    ready, d3 <entity> <slot> 0 releasing it, the DronePoints) put this one
    away and show the slot as it is here."""
    now = time.monotonic() if now is None else now
    with _lock:
        st = _P.get(entity)
        if st is None or not 0 <= slot < 3:
            return []
        last = st.setdefault("refused", {})
        if now - last.get(slot, -1e9) < REFUSED_EVERY:
            return []
        last[slot] = now
    return [drone_packet(entity, player_id, score, now), b"\xd3" + struct.pack("<IBI", entity, slot, 0),
            drone_point(entity, score, now)]


def reserve(entity: int, slot: int, score: int = 0, now: float | None = None):
    """Client ReserveDrone d3 <slot>. Returns (to_all, to_owner)."""
    now = time.monotonic() if now is None else now
    obj = _new_object()
    with _lock:
        st = _P.get(entity)
        if st is None or not 0 <= slot < 3:
            return [], []
        s = st["slots"][slot]
        if s is None or st["used"][slot] or points(entity, score, now)[slot] < call_cost(st, s["drone"]):
            return [], []
        _OBJ[obj] = {"owner": entity, "slot": slot, "drone": s["drone"], "item": s["item"],
                     "uid": s["uid"], "called": False, "reserved_at": now}
        st["pending"][slot] = obj
        gun = DRONES[s["drone"]][0]
        to_all = [b"\xb5" + struct.pack("<IBHH", entity, 7, gun, 0xFFFF) + B5_TAIL]
        # SyncBulletCount 9c: the drone controller holds one "shot", the
        # deploy. The official server sent it to the owner after the d3 in
        # 1,260 of 1,330 calls (~65 ms after the b5). Without it the deploy
        # never used the controller up: LAWS and Hydra went down, but the
        # placement view stayed on screen with "Deploy L Button" and a ghost
        # in front of the sights (Oct 24: players' screenshot).
        to_owner = [b"\xd3" + struct.pack("<IBI", entity, slot, obj),
                    b"\x9c" + struct.pack("<IQHHH", entity, 0, gun, 1, 0)]
        return to_all, to_owner


def _new_object() -> int:
    """A drone's object id comes from the match's one object counter (bots'
    dropped guns, grenades, shells), as on the official server, where drones
    and other objects were numbered together. Our drones had their own range
    from 0x6000, which the other objects and the characters' ids (one more
    every respawn, never reset) reach after a day or so of play: a bot could
    then share an id with a live drone (review, Oct 24)."""
    import sys
    b = sys.modules.get(__package__ + ".bots")
    if b is not None and hasattr(b, "new_object"):
        return b.new_object()
    with _lock:
        obj = _next[0]
        _next[0] += 1
        return obj


# drone_info launchtype "strike": callquantity aircraft, callinterval apart,
# each flying to its own target. Official (1,200 Strikers in 437 replays, 86
# called by the recording player): the Striker's a2 is 78 bytes, <u32 object>
# <36 bytes position, rotation, direction> <u8 3> <3 x (f32 x, f32 0, f32 z)>,
# the points picked on the tablet map. The server sent three a1s, 400-450 ms
# apart, each a new object id with one of the points as the 12 bytes at
# offset 43 (zeros for every other drone), f32 0 at 55 (the HP for every
# other drone) and the owner's player id at 59: 63 bytes like every a1. The
# owner's game flies each one in from x ~ -29,000 at the point's z (heading
# +x, at 8,000-8,500 up) and drops its bomb (C 96 9110 "to" = the point).
# Ours pasted the whole 77-byte body in: one 99-byte a1, so the game read the
# point from the count byte on (03 + 11 bytes of point 1: x, z ~0 or huge),
# the HP and the owner id from the points, and only one plane came, bombing
# about the map's 0,0 (Oct 25). The Orca carrier / sentinel (one
# aircraft, 42-byte a2) got the call position as its point (87.rep).
STRIKE = {6: (3, 0.4), 23: (1, 0.4), 25: (1, 0.4)}

# drone_info carrier_type: the Metal Reaper (14) and the other walkers come
# down from an Orca carrier (23: launchtype strike, controltype dropship).
# Official (all 5 Reapers called by the recording player, 40, 49, 50, 67,
# 87.rep): the a2 of the reserved Reaper drew the a1 of drone 23, in the
# strike layout (target = the a2's position); 6.6-7.1 s later, as the
# carrier got there, the owner's game sent CallDrone a1 <slot> <where it
# lets go> and the server answered with the walker's own a1 (drone 14, a
# new object, its HP; its b1 03 carries drone_info spawn_item 5574). It
# fell, landed, and about 2 s after its a1 the owner's game asked to drive
# it (C 9e <walker>). The game's offline mode makes the same swap (d3
# handler 0x140315ce0: drones 14 and 33 use drone 23). Ours answered the
# a2 with the Reaper's a1: the walker stood at the call point, never landed,
# and the game never asked for it: the player stayed on foot with their
# pistol out (Oct 25).
CARRIER = {14: 23, 33: 23, 36: 23, 37: 23}
SPAWN_ITEM = {14: 5574, 33: 5574, 36: 5574, 37: 5574}
DROP_WAIT = 20.0      # s after the carrier's call that its drop is taken


# The drone cycle's restart when the last slot called is a carrier (Nov 10: their Orca was their third drone,
# the cycle started again at its d1, their DronePoints said every slot free with
# 0 points while it flew, and their game never asked for the drop; with
# !drones the other slots stayed charged, nothing restarted, and the Reaper
# dropped 6.4 s in). Official, the 136 Orcas called by the recording player:
# the restart's all-free DronePoint came before 7 of them dropped, but just
# before the drop. Here a carrier's restart waits for its drop (drop), or
# DROP_WAIT if none comes (tick). match_settings "carrier_reset_at_drop".
def _restart_cycle(st: dict, score: int, now: float) -> None:
    st["used"] = [False] * 3
    st["cycle"] = now
    st["bonus"] = 0
    st["score0"] = score
    st.pop("reset_at_drop", None)


def match_hook(key: str, default):
    """A match_settings value through the hook login_flow installs (the
    default with none)."""
    fn = _KEPT.get("settings_hook")
    if fn is None:
        return default
    try:
        return fn().get(key, default)
    except Exception:
        return default
REDROP_SECONDS = 10.0  # a second drop a1 for the same slot this soon is ignored


def _strike_a1s(entity: int, obj: int, o: dict, payload: bytes, spare: list, now: float,
                player_id: int) -> bytes:
    """With the lock held: the a1 of a strike drone's first aircraft (the
    called object), and the others kept as their own objects, each with its
    a1 and the time it is due (sent by due_announcements)."""
    count, interval = STRIKE[o["drone"]]
    head = payload[5:41]
    n = payload[41] if len(payload) > 41 else 0
    points = [payload[42 + 12 * i:54 + 12 * i] for i in range(min(n, 8)) if len(payload) >= 54 + 12 * i]
    if not points:
        points = [payload[5:17]]                     # no points: where it was called
    planes = [obj] + list(spare)[:count - 1]
    first = b""
    for i, plane in enumerate(planes):
        target = points[min(i, len(points) - 1)]
        a1 = (b"\xa1" + struct.pack("<HI", o["drone"], plane) + head + target
              + struct.pack("<fI", 0.0, player_id))
        if i == 0:
            o["target"] = target
            first = a1
            continue
        _OBJ[plane] = {"owner": entity, "slot": o["slot"], "drone": o["drone"], "item": o["item"],
                       "uid": o["uid"], "called": False, "plane_of": obj, "target": target,
                       "hp": o["hp"], "player_id": player_id, "dir": o.get("dir"),
                       "call_pos": o.get("call_pos"), "due": now + i * interval, "a1": a1}
    return first


# The official order around a call ("drone_official_order"; Nov 8:
# the owner's game built a second copy of Observers, Orcas and drones 3,
# 4, 19 and 35, a second d1 for the same object). All the official calls by
# the recording player in 1,200 recordings (2,100, every drone type): before
# the a1 only the ContributionPoint ad (no DronePacket d2: 292 of 318 UAVs,
# 16 of 20 Observers); after the owner's d1: d3 (the slot) first, then
# DronePoint c9 + DronePacket d2, twice ("d3 c9 d2 c9 d2": 263 of 318 UAVs,
# 20 of 20 Observers, 18 of 21 Orcas). Ours: d2 (ready) before the a1, then
# d2, d3, c9 (c9) after the d1, from one recording (04.rep).
OFFICIAL_ORDER = False


def call(entity: int, payload: bytes, score: int = 0, now: float | None = None, player_id: int = 0,
         official_order: bool | None = None):
    """Client CallReserveDrone a2 <u32 object> <position...>.
    Returns (to_all, to_owner). CallDrone a1 ends with the owner's player id
    (official: every a1, e.g. 10.rep's Hydra ...4d180600 = 0x6184d, the
    recording player). Ours sent 0: no game knew whose drone it was, so the
    owner's game only took control once the AddFieldObject came (1.5 s
    late), and nobody's minimap could tell friend from foe (Oct 23, the owner)."""
    now = time.monotonic() if now is None else now
    if len(payload) < 5:
        return [], []
    obj = struct.unpack_from("<I", payload, 1)[0]
    # a strike drone's other aircraft get their own objects (taken before the
    # lock, as in reserve(): the object counter is bots')
    peek = _OBJ.get(obj)
    spare = [_new_object() for _ in range(STRIKE[peek["drone"]][0] - 1)] \
        if peek is not None and peek.get("drone") in STRIKE else []
    with _lock:
        o = _OBJ.get(obj)
        st = _P.get(entity)
        if o is None or st is None or o["owner"] != entity or o["called"] or o.get("plane_of"):
            return [], []
        # DronePacket d2 with the drone still ready, then the a1 (official,
        # 04.rep UAV recon: d2, ContributionPoint, a1 in the same frame)
        before = drone_packet(entity, player_id, score, now)
        o["called"] = True
        o["called_at"] = now
        used = (o["drone"], o.get("uid", 0))     # before a carrier takes its place
        if len(payload) >= 17:
            x, y, z = struct.unpack_from("<3f", payload, 5)
            o["call_pos"] = struct.pack("<3h3h", *(_i16(v) for v in (x, y, z)), 0, 0, 0)
        if len(payload) >= 41:
            o["dir"] = _dir6(struct.unpack_from("<3f", payload, 29))
        slot = o["slot"]
        st["used"][slot] = True
        # (Dec 23, a tester: a box's drone is free once) "granted" was
        # never taken back, so its slot was full again with each new cycle, and with no other drone in the slots every call
        # starts one: a single box gave the same drone without end. Match setting "drone_box_once" (off).
        if slot in st.get("granted", ()) and match_hook("drone_box_once", False) is True:
            st["granted"].discard(slot)
            o["was_granted"] = True
        st["pending"].pop(slot, None)
        carrier = CARRIER.get(o["drone"])
        if carrier is not None:
            # the carrier flies in; the walker comes with the owner's a1
            # when it gets there (drop())
            st.setdefault("drops", {})[slot] = {"drone": o["drone"], "uid": o["uid"], "at": now,
                                               "carrier": obj}
            o["drone"] = carrier
            o["item"] = 0xFFFF           # official carrier b1 03: item ffff
        _gun, _cp, hp, _att, _dur = DRONES[o["drone"]]
        hp = hp * _rate(st, "hp")
        o["dur_rate"] = _rate(st, "duration")
        body = payload[1:42]               # the object and 37 bytes: only a strike's call has more (its targets, below)
        o["hp"] = float(hp)
        o["player_id"] = player_id
        if o["drone"] in STRIKE and len(payload) >= 41:
            a1 = _strike_a1s(entity, obj, o, payload, spare, now, player_id)
        else:
            a1 = b"\xa1" + struct.pack("<H", o["drone"]) + body + bytes(11) + struct.pack("<fI", float(hp), player_id)
        # The slot's release (d3 <entity> <slot> 0) and the DronePoints go
        # out once the owner's game says the drone is active (C d1), as on
        # the official server (10.rep, 05.rep: a1, then the client's d1, then
        # d3 and c9). Sent with the a1, before the d1, the owner's game gave
        # up on the drone it was placing ("DroneUseLog [12]", a second d1
        # with 7f) and kept a ghost of it in hand (Oct 24, the owner's Hydra).
        # After the owner's d1 the official server sent d2 again, now with
        # the slot no longer ready, then d3 releasing it (04.rep: d1, cc, d2
        # 000000, d3). Without these d2s the owner's game kept the drone
        # "ready": a UAV launcher or a deployable stayed in front of the gun
        # with "Deploy L Button", through deaths too (Oct 25, the owner's clip).
        official = OFFICIAL_ORDER if official_order is None else bool(official_order)
        after = [b"\xd3" + struct.pack("<IBI", entity, slot, 0), drone_point(entity, score, now)]
        reset = all(st["used"][i] or st["slots"][i] is None or restricted(st["slots"][i]["drone"])
                    for i in range(3))     # (a slot the room's Drone Limit left out counts as used)
        if reset and carrier is not None and match_hook("carrier_reset_at_drop", True):
            # the last slot's carrier: the cycle starts again once it drops
            # its walker (see _restart_cycle)
            st["reset_at_drop"] = (slot, now)
            reset = False
        if official:
            after.append(drone_packet(entity, player_id, score, now))
        if reset:
            # every drone used once: the cycle starts again
            _restart_cycle(st, score, now)
            after.append(drone_point(entity, score, now))
        if official:
            if not reset:
                after.append(drone_point(entity, score, now))
            after.append(drone_packet(entity, player_id, score, now))     # d3 c9 d2 c9 d2
        else:
            after.insert(0, drone_packet(entity, player_id, score, now))
        held = o.pop("fire_echo", None)
        o.pop("fire_echo_at", None)
        if held:
            # the tablet's own f3 03 / f0 echoes, held from before the a2
            # (hold_carrier_echo): after the d3, as the official batch had them
            k = next((i + 1 for i, m in enumerate(after) if m[:1] == b"\xd3"), 0)
            after = after[:k] + held + after[k:]
            o["trigger_echoed"] = True
        o["after_active"] = after
        # records and challenges (login_flow: Records > Drones, "Use a
        # Stalker Drone", Oct 26: drone stats weren't tracked)
        hook = _KEPT.get("use_hook")
        if hook is not None:
            try:
                hook(entity, *used)
            except Exception:
                pass
        return ([a1] if official else [before, a1]), []


def direct_call(entity: int, payload: bytes, score: int = 0, now: float | None = None,
                player_id: int = 0):
    """Client CallDrone a1 <u8 slot> <37 bytes, as an a2's after its object>.
    Official (all 767 replays, 5 by the recording player): the owner's game
    sends it when the Orca carrier it called for a walker (CARRIER) gets to
    the point: S a1 of the walker to everyone, the owner's d1, its
    DronePoints, b1 03; no AddPlayerWeapon or ReserveDrone (see drop()).
    With no carrier of theirs on its way for that slot, the slot's drone is
    called from here as if reserved and called (a game that never got its
    d3 answer). Returns (to_all, to_owner)."""
    if len(payload) < 39:
        return [], []
    dropped = drop(entity, payload, score, now, player_id)
    if dropped is not None:
        return dropped
    now = time.monotonic() if now is None else now
    with _lock:
        last = ((_P.get(entity) or {}).get("dropped") or {}).get(payload[1])
    if last is not None and now - last < REDROP_SECONDS:
        # a second drop for a walker just dropped (a second carrier in the
        # owner's game): not a call of its own
        return [], []
    _all, mine = reserve(entity, payload[1], score, now)
    if not mine:
        return [], []
    obj = struct.unpack_from("<I", mine[0], 6)[0]
    to_all, to_owner = call(entity, b"\xa2" + struct.pack("<I", obj) + payload[2:39], score, now, player_id)
    with _lock:
        o = _OBJ.get(obj)
        if o is not None:
            o["direct"] = True
            # no slot was reserved, so no release (d3) after the d1
            o["after_active"] = [m for m in o.get("after_active") or [] if m[:1] != b"\xd3"]
    return to_all, to_owner


def drop(entity: int, payload: bytes, score: int = 0, now: float | None = None,
         player_id: int = 0):
    """The owner's a1 <slot> <position, rotation, direction> 00 as their
    carrier lets go of its walker: the walker's a1 to everyone (official
    40.rep: a1 0e00 <new object> <the a1's 37 bytes> 11 x 00 <f32 1800>
    <player id>), or None when no carrier of theirs is on its way for that
    slot. After its d1: DronePacket and DronePoint to the owner, no d3
    (nothing was reserved). Returns (to_all, to_owner) or None."""
    now = time.monotonic() if now is None else now
    if len(payload) < 39:
        return None
    slot = payload[1]
    with _lock:
        st = _P.get(entity)
        d = (st or {}).get("drops", {}).get(slot)
        if d is None or now - d["at"] > DROP_WAIT:
            return None
    obj = _new_object()          # bots' object counter, outside the lock
    with _lock:
        st = _P.get(entity)
        d = (st or {}).get("drops", {}).pop(slot, None)
        if d is None:
            return [], []
        st.setdefault("dropped", {})[slot] = now
        drone = d["drone"]
        hp = float(DRONES[drone][2]) * _rate(st, "hp")
        o = {"owner": entity, "slot": slot, "drone": drone, "item": SPAWN_ITEM.get(drone, 0xFFFF),
             "uid": d["uid"], "called": True, "called_at": now, "hp": hp, "player_id": player_id,
             "direct": True, "carrier": d["carrier"], "dur_rate": _rate(st, "duration")}
        x, y, z = struct.unpack_from("<3f", payload, 2)
        o["call_pos"] = struct.pack("<3h3h", *(_i16(v) for v in (x, y, z)), 0, 0, 0)
        o["dir"] = _dir6(struct.unpack_from("<3f", payload, 26))
        if (st.get("reset_at_drop") or (None,))[0] == slot:
            _restart_cycle(st, score, now)
        o["after_active"] = [drone_packet(entity, player_id, score, now), drone_point(entity, score, now)]
        _OBJ[obj] = o
        a1 = (b"\xa1" + struct.pack("<HI", drone, obj) + payload[2:39] + bytes(11)
              + struct.pack("<fI", hp, player_id))
    return [a1], []


CONTROL_GRACE = 2.0       # s past a controlled drone's time before control comes back anyway


def switch_control(entity: int, payload: bytes, now: float | None = None) -> list[bytes]:
    """Client SwitchControlCharacter 9e <u32 target>: the player takes over
    their own drone (target = it) or comes back (target = their own
    entity). Everyone gets 9e <from> <to> (official: S 9e <player> <mech>
    on the way in; S 9e <mech> <player> when the player came back, the mech
    was destroyed or its time ran out)."""
    if len(payload) < 5:
        return []
    now = time.monotonic() if now is None else now
    target = struct.unpack_from("<I", payload, 1)[0]
    with _lock:
        if target == entity:
            for obj, o in list(_OBJ.items()):
                if o.get("owner") == entity and o.get("controlled"):
                    if o.get("drone") in SERVER_ENDS and not o.get("destroyed"):
                        return _walker_left(obj, o)
                    return _control_back(obj, o)
            return []
        o = _OBJ.get(target)
        if o is None or o.get("owner") != entity or not o.get("called") or o.get("destroyed"):
            return []
        o["controlled"] = True
        o["control_until"] = o.get("called_at", now) + duration_s(o) + CONTROL_GRACE
        return [b"\x9e" + struct.pack("<II", entity, target)]


# A walker its driver leaves (Nov 10: they left Reaper 0x2018 3.7 s in, it
# stood on, and they got back in 3 s later). Official, 300 recordings: every
# walker drive ended with the walker's 99 01 + 8f and then 9e <mech> <player>,
# never a 9e alone (13 drives, 10.4-28.2 s). Leaving it ends it the same way.
def _walker_left(obj: int, o: dict) -> list[bytes]:
    """With the lock held: the walker blows up and its driver is back."""
    hp = float(o.get("hp", DRONES[o["drone"]][2]))
    fallback = (0.0, 0.0, 0.0)
    call = o.get("call_pos")
    if call and len(call) >= 6:
        fallback = tuple(float(v) for v in struct.unpack_from("<3h", call, 0))
    o["destroyed"] = True
    out = destroyed_msgs(obj, fallback, hp) + _control_back(obj, o)
    _OBJ.pop(obj, None)
    return out


def _control_back(obj: int, o: dict) -> list[bytes]:
    """With the lock held: the player leaves a drone they were in."""
    if not o.get("controlled"):
        return []
    o["controlled"] = False
    return [b"\x9e" + struct.pack("<II", obj, o["owner"])]


def control_timeouts(now: float | None = None) -> list[bytes]:
    """Controlled drones whose time is over and whose end the owner's game
    never reported: control goes back to the player."""
    now = time.monotonic() if now is None else now
    out = []
    with _lock:
        for obj, o in _OBJ.items():
            if o.get("controlled") and now >= o.get("control_until", now + 1):
                out += _control_back(obj, o)
    return out


def field_object(obj: int, pos12: bytes | None = None, dir6: bytes | None = None) -> bytes:
    """AddFieldObject b1 03 for a called drone (to all). pos12: 3 x i16
    position + 3 x i16 rotation; dir6: 3 x u16 direction.

    The game reads (ironsight.exe 0x140311d40): u8 kind, u16 drone, u16
    item, u64 uid, u32 object, 6 position, 6 rotation, 6 direction, u32
    owner, u32, 6, u32, u32, u8, u8, u32. Every official one ends with
    owner, 10 x 00, u32 2, u32 -1, u8 0, u8 0, u32 0 (4,000+ in the
    replays). Ours had 12 zero bytes after the owner: the game read 0x20000
    for the 2, 0xffff0000 for the -1 and 0xff for both u8s. Flying drones
    did not mind; a LAWS or Hydra went down with no deploy animation, did
    nothing, and the one being placed stayed on screen in the way of the
    sights (Oct 24, the owner)."""
    o = _OBJ[obj]
    pos = (pos12 or bytes(12))[:12].ljust(12, b"\x00")
    direction = (dir6 if dir6 is not None else o.get("dir", bytes(6)))[:6].ljust(6, b"\x00")
    # u32 0 and a strike aircraft's target, 3 x i16 truncated (official: every
    # Striker plane's b1 03, 3,227 of them; the Orca's: its call position)
    target = o.get("target")
    if target and len(target) == 12:
        mid = bytes(4) + struct.pack("<3h", *(_trunc16(v) for v in struct.unpack("<3f", target)))
    else:
        mid = bytes(10)
    return (b"\xb1\x03" + struct.pack("<HHQI", o["drone"], o["item"] & 0xFFFF, o["uid"], obj)
            + pos + direction + struct.pack("<I", o["owner"]) + mid
            + struct.pack("<IiBBI", 2, -1, 0, 0, 0))


def _dir6(vec) -> bytes:
    """A unit vector as the game reads it: u16 v, v * (1 / 32767.5) - 1
    (truncated, as the official server did: 22.rep LAWS -0.8827 -> 3843)."""
    out = []
    for v in vec:
        try:
            out.append(max(0, min(0xFFFF, int((float(v) + 1.0) * 32767.5))))
        except (ValueError, OverflowError):
            out.append(32768)
    return struct.pack("<3H", *out)


def _angle16(deg: float) -> int:
    """Degrees as the game reads a rotation: i16 * 360 / 65536 (truncated:
    22.rep LAWS yaw 117.77 -> 21439)."""
    try:
        v = int(float(deg) * 65536.0 / 360.0) & 0xFFFF
    except (ValueError, OverflowError):
        return 0
    return v - 0x10000 if v >= 0x8000 else v


D1_MIN = 55     # C d1: ... <3 f32 position at 31> <3 f32 rotation at 43>


def second_activation(entity: int, payload: bytes):
    """The drone id when this d1 is a second one for a drone already
    announced (its owner's game built another copy), else None."""
    if len(payload) < 5:
        return None
    obj = struct.unpack_from("<I", payload, 1)[0]
    with _lock:
        o = _OBJ.get(obj)
        if o is None or o.get("owner") != entity or not o.get("announced"):
            return None
        n = o["d1s"] = o.get("d1s", 1) + 1
        return o.get("drone") if n == 2 else None


def announce_active(entity: int, payload: bytes) -> list[bytes]:
    """The owner's first DroneActive d1 announces the drone to everyone
    (AddFieldObject b1 03) where the owner's game put it: the d1's position
    and rotation, the a2's direction. The official server did this for
    every drone (every one of its b1 03 for the recording player's own
    drones carried the d1's numbers, ~28 ms later). Ours waited for the
    owner's next movement update and used the 12 bytes there, about a metre
    away from where the game had put a LAWS or Hydra down; the game moved it
    and sent a second d1."""
    if len(payload) < D1_MIN:
        return []
    obj = struct.unpack_from("<I", payload, 1)[0]
    pos = struct.unpack_from("<3f", payload, 31)
    rot = struct.unpack_from("<3f", payload, 43)
    if not _finite(*pos, *rot):
        return []
    with _lock:
        o = _OBJ.get(obj)
        if o is None or o.get("owner") != entity or not o.get("called") or o.get("announced"):
            return []
        o["announced"] = True
        pos12 = struct.pack("<3h3h", *(_trunc16(v) for v in pos), *(_angle16(v) for v in rot))
        o["last12"] = pos12
        return [field_object(obj, pos12)]



# The Orca carrier and the walkers it brings (Metal Reaper...): their
# AddFieldObject b1 03 goes to the owner too. Official: 19 of 21 carriers
# called by the recording player got it ~25 ms after the owner's d1, and so
# did the walker after its drop (01/09.rep: a1, d1, b1 03 0e00, then
# the owner's 9e ~1.9 s later). Ours kept every b1 from the owner (the
# carried LaWS / Hydra ghosts, see login_flow.drone_msg); the carrier flew
# in, but the owner's game never let the walker go (no a1 drop) and the
# player never got in (Oct 26).
# The Observer (7, flown by its owner) too: official, 20 of the 21 Observers
# called by the recording player got their own b1 03. Without it the owner's
# game gave the drone up after 6-7 s of its 30 (8f 03 "done"; Oct 27), and it marked nobody (Oct 26).
# The Escort (13, and 26 its operation twin) too, back in the loadout with
# a newer launcher: the official server sent the owner its drones' b1 03
# in nearly every recording, and it is the owner's game that flies it.
OWNER_FIELD_OBJECT = {23, 14, 33, 36, 37, 7, 13, 26}


# The owner's b1 03 at once with the a1 ("owner_b1_with_a1": drone ids). Official: the caller's carrier b1 03 came
# 21-27 ms after its a1 (01, 09, 16.rep: players a ping away); ours goes
# after the owner's d1 has reached us, plus 120 ms: ~250 ms at 130 ms ping.
# Every carrier and Observer an owner's game got that late it built twice
# (two d1s, Nov 3: 2 of 2 Orcas, 1 of 1 Observer; no other drone),
# and neither Orca ran its drop: no Metal Reaper. The official carrier's b1
# 03 put it where the caller's game starts it: on the call's z, 292-300 m
# towards -x, 65-72 m up, yaw -90 (0xbfff); the d1 then carries the same.
CARRIER_START = (-29600.0, 7000.0)
CARRIER_YAW = 0xBFFF
# The Observer (7): the caller's game starts it 155 above the call point,
# facing the call's yaw (official a player 6, 7, 9.rep: d1 and b1 03 = the
# a2's x, y + 155, z and its yaw, pitch and roll 0; the b1 03 came 18-107 ms after the
# a1, one d1 each).
OBSERVER_RISE = 155.0
EARLY_B1_DRONES = (23, 7)


def owner_b1_early(entity: int, payload: bytes, only) -> list[bytes]:
    """The owner's own b1 03 for the carrier or Observer they just called
    (a2 payload), sent straight after its a1, when its drone is in only;
    marks the drone so the d1 doesn't send the owner another."""
    if len(payload) < 29 or not only:
        return []
    obj = struct.unpack_from("<I", payload, 1)[0]
    x, y, z = struct.unpack_from("<3f", payload, 5)
    rx, ry, rz = struct.unpack_from("<3f", payload, 17)
    if not _finite(x, y, z, rx, ry, rz):
        return []
    with _lock:
        o = _OBJ.get(obj)
        if (o is None or o.get("owner") != entity or not o.get("called") or o.get("drone") not in EARLY_B1_DRONES
                or o.get("drone") not in only or o.get("owner_b1_early")):
            return []
        if o["drone"] == 23:
            pos12 = (struct.pack("<3h", _trunc16(x + CARRIER_START[0]), _trunc16(y + CARRIER_START[1]), _trunc16(z))
                     + struct.pack("<3H", 0, CARRIER_YAW, 0))
        else:
            # the yaw as its u16 bits: _angle16 is signed, and a call facing
            # past 180 degrees failed here (the test server, Nov 5,
            # "'H' format requires 0 <= number <= 65535") after the drone
            # was already marked, so its owner got no b1 03 at all
            pos12 = (struct.pack("<3h", _trunc16(x), _trunc16(y + OBSERVER_RISE), _trunc16(z))
                     + struct.pack("<3H", 0, _angle16(ry) & 0xFFFF, 0))   # the d1 keeps the yaw only
        o["owner_b1_early"] = True
        return [field_object(obj, pos12)]


def owner_had_b1_early(payload: bytes) -> bool:
    """Did this d1's drone get its owner's b1 03 with the a1 already?"""
    if len(payload) < 5:
        return False
    with _lock:
        o = _OBJ.get(struct.unpack_from("<I", payload, 1)[0])
        return bool(o and o.get("owner_b1_early"))


def owner_sees_field_object(payload: bytes) -> bool:
    """Does this drone's b1 03 go to its owner as well?"""
    if len(payload) < 5:
        return False
    with _lock:
        o = _OBJ.get(struct.unpack_from("<I", payload, 1)[0])
        return o is not None and o.get("drone") in OWNER_FIELD_OBJECT

_BLOCKS = ((0x02, 25), (0x20, 12), (0x04, 15), (0x08, 12))   # as login_flow._STATE_BLOCKS


def _entries(inner: bytes):
    """(mask, entity, offset of the first block) of each entry of an 84."""
    o = 2
    while o + 5 <= len(inner):
        fl = inner[o]
        ent = struct.unpack_from("<I", inner, o + 1)[0]
        o += 5
        if fl == 0x10:
            o += 16
            continue
        if fl & ~0x2E:
            return
        yield fl, ent, o
        o += sum(size for bit, size in _BLOCKS if fl & bit)


D1_WAIT = 0.4   # s: how long a called drone waits for its d1 before an 84 may announce it


def note_state(entity: int, inner: bytes, now: float | None = None) -> list[bytes]:
    """The owner's movement update 84 carries its drones as <mask> <u32
    object> and the 0x02 block (u16 u16 5 bytes <3 i16 position> <3 i16
    rotation> ...). Every one keeps the drone's latest place (for where it
    goes down when shot, below). Fallback for a drone whose d1 has not come
    D1_WAIT after the call: the first such update announces it (b1 03, to
    all) with those 12 bytes (53.rep: ~50 ms after the call). The mask is
    0a, not just 02, for most drones (10.rep: Hydra, LAWS)."""
    now = time.monotonic() if now is None else now
    with _lock:
        live = {obj for obj, o in _OBJ.items()      # its controller's 84 (a hacked drone: the hacker's)
                if side_of(o) == entity and o["called"] and not o.get("destroyed")}
        out = []
        if not live:
            return out
        for fl, ent, o in _entries(inner):
            if ent not in live or not fl & 0x02 or o + 21 > len(inner):
                continue
            d = _OBJ[ent]
            new12 = bytes(inner[o + 9:o + 21])
            if d.get("drone") in KAMIKAZE:
                _note_moved(d, new12, now)
            d["last12"] = new12
            if not d.get("announced") and now - d.get("called_at", now) >= D1_WAIT:
                d["announced"] = True
                out.append(field_object(ent, inner[o + 9:o + 21]))
        return out


def has_live_drone(entity: int) -> bool:
    """Does this player have a called drone that is still up?"""
    with _lock:
        return any(o["owner"] == entity and o["called"] and not o.get("destroyed") for o in _OBJ.values())


# Drones the player drives (drone_info.xml controltype drive, missile_blade, missile_manual_control, crawler,
# stalker, bomber): while one is up, the player's game is the drone (Nov 20).
PILOTED = frozenset({7, 8, 14, 17, 20, 22, 24, 30, 31, 32, 33, 37, 40})


def piloting(entity: int) -> bool:
    """Is this player driving one of their drones right now (PILOTED, called and still up)?"""
    with _lock:
        return any(o["owner"] == entity and o["called"] and not o.get("destroyed") and o.get("drone") in PILOTED
                   for o in _OBJ.values())


ANNOUNCE_AFTER = 1.5     # s: drones that never show up in the owner's 84 (UAVs)

# Height of the announcement above the call point, as the official server
# placed these drones (median over 550 replays, Oct 23): the flying ones
# appear up in the air (Zeus ~105 m, keeping clear of buildings; drone_info
# moveheight 5500), some deployed ones 30 cm lower than the call point. Ours
# announced every drone at the call point: Zeus flew through walls at the
# height of Titan's rocket (a player, Oct 23) and deployables floated.
ANNOUNCE_RISE = {3: 3770, 4: 3770, 95: 3770,      # UAV recon / jammer (circling)
                 6: 8057,                          # striker
                 12: 10470,                        # zeus
                 23: 7071, 25: 7071,               # orca carrier / sentinel
                 9: -30, 15: -30, 19: -30, 34: -30, 35: -30}


def due_announcements(now: float | None = None) -> list[bytes]:
    """Drones called a while ago that no movement update carried (circling
    UAVs, deployed drones): announce them at the call position. 04.rep: the
    UAV recon's AddFieldObject came ~1 s after the call without any 84."""
    now = time.monotonic() if now is None else now
    out = []
    with _lock:
        for obj, o in _OBJ.items():
            # a strike drone's next aircraft (to everyone, as its first)
            if o.get("a1") and now >= o.get("due", now):
                o["called"] = True
                o["called_at"] = now
                out.append(o.pop("a1"))
        for obj, o in _OBJ.items():
            if o["called"] and not o.get("announced") and now - o.get("called_at", now) >= ANNOUNCE_AFTER:
                o["announced"] = True
                pos = o.get("call_pos")
                rise = ANNOUNCE_RISE.get(o["drone"], 0)
                if pos and rise:
                    x, y, z = struct.unpack_from("<3h", pos, 0)
                    pos = struct.pack("<3h", x, _i16(y + rise), z) + pos[6:]
                out.append(field_object(obj, pos))
    return out


def _trunc16(v: float) -> int:
    """A position as the official b1 03 carried it: truncated (22.rep LAWS
    1807.82 -> 1807)."""
    try:
        return max(-32768, min(32767, int(v)))
    except (ValueError, OverflowError):
        return 0


def _i16(v: float) -> int:
    try:
        return max(-32768, min(32767, int(round(v))))
    except (ValueError, OverflowError):
        return 0


# The Escort Drone (13; 26 escort_o, 39 the tutorial's) follows its owner
# and fights on its own. Official (a recording, Dec 2022, the only recording
# with escorts): its states cycle 5 (engage) -> 6 -> 3 (break off) -> 4 ...;
# every game that sees it asks for the next step about every 4 ms (7-8 times)
# until the server's echo arrives, and the server echoed each step once (no
# drone in 400 recordings got the same state twice in a row). Echoing every
# request would send ~80 copies a step to everyone: repeats are dropped.
ESCORTS = {13, 26, 39}


# Picking a placed drone up again (F, "Re-deploy"): every drone_info
# controltype "deploy" drone. The owner's game sends ChangeWeapon 85 07 (the
# drone controller, gun 9000) and 99 01 <drone> 5; the official server sent
# everyone b5 <owner> 07 <u16 controller> ffff + B5_TAIL (the same b5 as a
# ReserveDrone) and then the echo of the 5 (44 of 44 of the recording
# player's pick-ups, 118 of 118 of others'). The game then asks for 6 itself,
# and puts it down again with 3 and 4 (echoed), using the controller's one
# round. Ours echoed the 5 alone: the drone hung on the player as a ghost,
# the controller never came to hand, and it couldn't be put down again (Oct
# 26).
DEPLOY_TYPES = {9, 15, 19, 28, 34, 35, 96, 97, 98, 99}
PICKED_UP = 5
# Put down (Nov 9, a player, Cruise CTF). The owner's game says a deployable is
# down with 99 01 <obj> 3, then 4, ~1.2 s after the call (885 official
# recordings: 35 of 35 LAWS, Hydra, Sentry, Flytrap and RWLC calls; no 8f
# 0x86 in any of them). Ours waited for an 8f 0x86 that player's game never
# sent, so their Flytrap, LAWS and RWLC counted as still in their hands: ended
# at their respawn (unplaced_left_behind) and never a target for the bots.
DOWN_STATE = 4


def object_state(payload: bytes, sender: int | None = None, dead_escorts_quiet: bool = False) -> list[bytes]:
    """Client ChangeObjectState 99 01 <u32 object> <u32 state>: echoed to
    all with u32 0 and the server time appended. 99 00 <u32 object> <u32
    target> (a LAWS locking on, 22.rep) went back to everyone as the same
    10 bytes. sender: the entity of the player who sent it."""
    if len(payload) < 10:
        return []
    obj = struct.unpack_from("<I", payload, 2)[0]
    if obj not in _OBJ:
        return []
    if sender is not None:
        owner = side_of(_OBJ.get(obj))
        if owner is not None and owner != sender:
            return []          # only the object's controller (owner or hacker) reports its state (security audit Dec 24)
    if payload[1] == 0:
        return [payload[:10]]
    pick = []
    with _lock:
        o = _OBJ.get(obj)
        if (o is not None and o.get("drone") in DEPLOY_TYPES
                and struct.unpack_from("<I", payload, 6)[0] == PICKED_UP):
            if (sender is not None and side_of(o) != sender) or o.get("destroyed"):
                return []                # only its owner (or its hacker) picks it up
            gun = DRONES[o["drone"]][0]
            pick = [b"\xb5" + struct.pack("<IBHH", side_of(o), 7, gun, 0xFFFF) + B5_TAIL]
        if (o is not None and o.get("drone") in DEPLOYED and not o.get("placed")
                and struct.unpack_from("<I", payload, 6)[0] == DOWN_STATE
                and (sender is None or side_of(o) == sender)):
            o["placed"] = True
        if o is not None and o.get("drone") in ESCORTS:
            # (Nov 23) a shot-down Escort got its 99 01 <obj> 1 and 8f from us,
            # but its owner's game went on stepping it (5 -> 6 -> 3 -> 4), and each step echoed to everyone put it
            # back in the air over its owner until its time ran out. dead_escorts_quiet (match setting
            # "escort_dead_no_state"): a destroyed Escort's steps go to no one.
            if dead_escorts_quiet and (o.get("destroyed") or o.get("hp", 1) <= 0):
                return []
            new = struct.unpack_from("<I", payload, 6)[0]
            if new == o.get("escort_state"):
                return []                # asked again before the echo got there
            o["escort_state"] = new
        if o is not None and o.get("drone") in KAMIKAZE:
            seen = o.setdefault("state_times", [])
            if len(seen) < 12:
                seen.append((struct.unpack_from("<I", payload, 6)[0],
                             int((time.monotonic() - o.get("called_at", time.monotonic())) * 1000)))
        if o is not None and o.get("drone") in HUNTERS:
            o["stalk_state"] = struct.unpack_from("<I", payload, 6)[0]
            if o["stalk_state"] in (STALK_LANDED, STALK_SEARCHING) and o.get("target") != -1:
                o.pop("target", None)      # a new hunt: the last target is dead or gone
    return pick + [payload[:10] + struct.pack("<II", 0, _now_ms())]


# The Stalker (drone 24): the owner's game flies it and reports its states
# (99 01 <obj> 3 landed, 4 searching, 5 chasing), but the target is the
# server's pick: 99 01 <obj> 7 <u32 target entity> <u32 ms> to everyone
# (official, 125 Stalkers in 68 replays: 188 such picks, none from a
# client). Ours never picked, so every Stalker sat where it landed for its
# 30 s (Oct 25). Picks were made 112-2179 cm away (median 1312)
# at enemies in sight, checked often (some within 0.1 s of the 4).
STALKER, CRAWLER = 24, 20
STALK_LANDED, STALK_SEARCHING, STALK_TARGET = 3, 4, 7
# The Crawler (drone 20) works the same way with state 6: 99 01 <obj> 6
# <target> from the server (1,651 in the replays, none from a client), then
# the owner's game drives it there (5) and blows it up (1). With nobody in
# reach the server sent the 6 with target 0 when its 5 s ran out, and it
# went off where it stood (Oct 25).
HUNTERS = {STALKER: STALK_TARGET, CRAWLER: 6}
STALKER_RANGE = 2000.0
# The Crawler only gets a target close by: official picks were 14-695 cm
# from the Crawler (median 313; 62 measured in 600 recordings), and its game
# goes off ~0.5 s after the pick wherever it is. Ours picked anyone within
# 20 m, so it dashed half a second toward someone far away and went off with
# nobody near (Oct 27; logs: 1 of 9 Crawlers hurt anyone).
HUNT_RANGE = {CRAWLER: 700.0}


def stalker_targets(find_enemy, now: float | None = None) -> list[bytes]:
    """For every searching Stalker or Crawler without a target, the enemy to
    chase: find_enemy(owner entity, (x, y, z), range) -> entity or None. A
    Crawler whose time is up gets target 0 (go off now)."""
    now = time.monotonic() if now is None else now
    with _lock:
        hunting = [(obj, o["owner"], o["drone"], struct.unpack_from("<3h", o["last12"], 0),
                    now - o.get("called_at", now) >= duration_s(o))
                   for obj, o in _OBJ.items()
                   if o.get("drone") in HUNTERS and o.get("called") and not o.get("destroyed")
                   and o.get("stalk_state") == STALK_SEARCHING and not o.get("target")
                   and len(o.get("last12") or b"") >= 6]
    out = []
    for obj, owner, drone, pos, expired in hunting:
        ent = find_enemy(owner, pos, HUNT_RANGE.get(drone, STALKER_RANGE))
        if ent is None:
            if not (drone == CRAWLER and expired):
                continue
            ent = 0
        with _lock:
            o = _OBJ.get(obj)
            if o is None or o.get("target") or o.get("stalk_state") != STALK_SEARCHING:
                continue
            o["target"] = ent or -1        # -1: told to go off, no new hunt
        out.append(b"\x99\x01" + struct.pack("<IIII", obj, HUNTERS[drone], ent, _now_ms()))
    return out


# What the owner's 8f <drone> 03 says sits in its u32 at offset 18 (official
# replays, every drone 8f with the official answer):
#   0x86  a deployable (Sentry 19, Flytrap 34, RWLC 35, ...) was put down:
#         99 01 <drone> 1 and 8f <drone> <3 f32 where> <0, yaw, 0> <f32 HP> 00
#         to everyone; the drone stays (the next 8f, 0x00, is its end)
#   0x0b  it ran out:  b8 <drone> 03 <f32 0>
#   0x00  it is done:  b8 <drone> 03 <f32 HP left> (often nothing at all)
# We answered every one with b8, so a sentry vanished the moment it was put
# down and the owner's game kept a ghost of it in hand, "Deploy" on screen
# and the drone keys dead for the rest of the match (Oct 24: a player's RWLC
# covering half the screen, a player).
PLACED = 0x86
RAN_OUT = 0x0B


def placed(payload: bytes, sender: int | None = None) -> list[bytes] | None:
    """Client 8f 03 with 0x86 for a drone of ours: the answer (once), else
    None when it is not a placement."""
    if len(payload) < 56 or payload[5] != 3 or struct.unpack_from("<I", payload, 18)[0] != PLACED:
        return None
    obj = struct.unpack_from("<I", payload, 1)[0]
    pos = struct.unpack_from("<3f", payload, 32)
    yaw = struct.unpack_from("<f", payload, 48)[0]
    with _lock:
        o = _OBJ.get(obj)
        if o is None or (sender is not None and side_of(o) != sender):
            return None
        if o.get("placed") or o.get("destroyed"):
            return []                    # the game says it twice (7f, then its slot)
        o["placed"] = True
        hp = float(o.get("hp", DRONES[o["drone"]][2]))
        if _finite(*pos, yaw):
            # shot down later, it falls where it was put down
            o["last12"] = struct.pack("<3h3h", *(_trunc16(v) for v in pos), 0, _angle16(yaw), 0)
    if not _finite(*pos, yaw):
        return []
    return [b"\x99\x01" + struct.pack("<IIII", obj, 1, 0, _now_ms()),
            b"\x8f" + struct.pack("<I3f3ffB", obj, *pos, 0.0, yaw, 0.0, hp, 0)]


def object_activate(payload: bytes, sender: int | None = None) -> list[bytes]:
    """Client ObjectActivate 8f <u32 object> 03 ...: the drone is done
    (expired or destroyed) -> RemoveFieldObject b8 <u32 object> 03 <f32>.
    Only the owner's game says when its drone is done: the other players'
    games report the end of the drones they see too (8f 03 with 0x0b), and
    the first of those used to take the drone away. A Crawler that drove up
    to its target was reported gone by the target's game 40 ms before its
    owner's report of the blast, which then found no drone and hurt no one
    (Oct 25)."""
    if len(payload) < 6 or payload[5] != 3:
        return []
    obj = struct.unpack_from("<I", payload, 1)[0]
    kind = struct.unpack_from("<I", payload, 18)[0] if len(payload) >= 22 else 0
    with _lock:
        o = _OBJ.get(obj)
        if o is not None and sender is not None and sender not in (o.get("owner"), side_of(o)):
            return []
        o = _OBJ.pop(obj, None)
        back = _control_back(obj, o) if o is not None else []
    if o is None:
        return []
    if o.get("destroyed"):
        # already ended by the server (shot down: destroyed_msgs went out
        # then); this 8f 03 is the owner's game confirming it, and gets no
        # answer. A second 99 01 + 8f put the Observer back up where the
        # report said (Oct 27), and the b8 sent instead from 165474d was no
        # official answer either: for ~390 drones of the recording players
        # that the server ended (official replays, every kind) the owner's
        # 8f 03 came in the same millisecond as the 99 01 + 8f, and nothing
        # but a lock-on (f8) ever followed for the drone; never a b8. With the b8 the
        # owner's game kept flying the Observer (Oct 27).
        return back
    hp = 0.0 if kind == RAN_OUT else float(o.get("hp", DRONES[o["drone"]][2]))
    timed_out = (kind == RAN_OUT or time.monotonic() - o.get("called_at", time.monotonic())
                 >= duration_s(o) - TIMED_OUT_MARGIN)
    if (o.get("drone") in END_WITH_BLAST
            or (o.get("drone") in BLAST_UNLESS_TIMED_OUT and not timed_out)) and len(payload) >= 56:
        pos = struct.unpack_from("<3f", payload, 32)
        direction = struct.unpack_from("<3f", payload, 44)
        if _finite(*pos, *direction):
            return back + [b"\x99\x01" + struct.pack("<IIII", obj, 1, 0, _now_ms()),
                           b"\x8f" + struct.pack("<I3f3ffB", obj, *pos, *direction, hp, 0)]
    return back + [b"\xb8" + struct.pack("<IBf", obj, 3, hp)]


# Drones the official server ended with 99 01 <drone> 1 and 8f <drone> <3 f32
# where> <3 f32 direction> <f32 HP left> 00 (34 bytes; position and direction
# from the owner's 8f 03 report, the HP it had) instead of b8: the first end
# report of every Striker (269 of 273 answered that way), Zeus, Gorgon, LaWS,
# Storm Shield, Stalker, Flytrap and Hydra; none of these ever got a b8
# (official replays, Oct 26). Ours sent b8, and the game kept the Zeus in the
# sky after its run (read-inferno). Spy, UAV, Jammer, Hellbird and Observer did get b8 and stay on it.
END_WITH_BLAST = {6, 9, 12, 15, 19, 24, 34, 35}
# The Observer (7) ended that way too unless its 30 s ran out: official, 87
# of 102 ends were 99 01 + 8f (median 12.4 s after the call, HP 0: shot
# down or crashed), the 15 b8s all 30.5 s after it. Ours sent b8 for every
# end; the owner's game kept flying it and repeating its 8f 03 until the
# 30 s were up, while everyone else's game had removed it (Oct 27).
BLAST_UNLESS_TIMED_OUT = {7}
TIMED_OUT_MARGIN = 1.0     # s before the drone's duration that counts as its time running out


def is_drone_object(obj: int) -> bool:
    return obj in _OBJ


FLYTRAP = 34      # drone_info 34, gun 9118 "flytrap" (a laser that downs grenades)

# Drones a player with the Hacker perk can take over (drone_info.xml
# <hacking>1</hacking>: Gorgon, LaWS, Storm Shield, Stalker, Flytrap, Hydra).
HACKABLE = {9, 15, 19, 24, 34, 35}


# Drones bots hide from though drone_info's attack flag is 0: the Zeus (12),
# a gunship that fires shells from ~55-105 m up (Nov 8).
EVADE_EXTRA = frozenset({12})


def has_fired(obj: int) -> bool:
    """Has this drone fired a shell yet (C 96 from its owner)?"""
    with _lock:
        o = _OBJ.get(obj)
        return o is not None and o.get("fired_at") is not None


def attack_drones(is_enemy) -> list[tuple]:
    """(object, drone, (x, y, z)) of every attack drone up (drone_info's
    attack flag: Hellbird, Hydra, Zeus, Blade, Firefly, ...) whose side
    is_enemy(side entity) says is an enemy, at its last place from its
    controller's movement updates (note_state). Drones that never send a
    place (UAVs, air strikes) are left out. For the bots (bots._evade_drone)."""
    up = []
    with _lock:
        for obj, o in _OBJ.items():
            if not o.get("called") or o.get("destroyed") or len(o.get("last12") or b"") < 6:
                continue
            info = DRONES.get(int(o.get("drone") or 0))
            if not info or not (info[3] or int(o.get("drone") or 0) in EVADE_EXTRA):
                continue
            up.append((side_of(o), obj, int(o["drone"]),
                       tuple(float(v) for v in struct.unpack_from("<3h", o["last12"], 0))))
    # (the caller's check runs outside this module's lock, as stalker_targets' does)
    return [(obj, drone, pos) for side, obj, drone, pos in up if side is not None and is_enemy(side)]


# Drones put down and left standing (drone_info: Gorgon 9, LaWS 15, Storm
# Shield / Sentry 19, Flytrap 34, Hydra / RWLC 35): what the bots shoot at
# when no enemy is in sight (Nov 8).
PLACED_KINDS = frozenset({9, 15, 19, 34, 35})


# The walkers an Orca drops (the Metal Reaper 14 and the rest of CARRIER's):
# driven by their caller, big and slow on the ground. The bots fight them as
# they fight the drones put down (Nov 10); before, the Reaper counted only as
# an attack drone to hide from.
WALKER_KINDS = frozenset(CARRIER)
# The Observer (7): flown by its owner, slow, marking whoever it sees; the bots
# shoot it too (Nov 10).
AIR_TARGET_KINDS = frozenset({7})


def walkers_up() -> list[tuple]:
    """(object, controller entity, (x, y, z)) of every walker (the Metal
    Reaper...) up, for the doors that open for whoever stands at them (Nov 11)."""
    up = []
    with _lock:
        for obj, o in _OBJ.items():
            if (int(o.get("drone") or 0) not in WALKER_KINDS or not o.get("called") or o.get("destroyed")
                    or o.get("hp", 1) <= 0 or len(o.get("last12") or b"") < 6):
                continue
            up.append((obj, side_of(o), tuple(float(v) for v in struct.unpack_from("<3h", o["last12"], 0))))
    return up


# The Escort Drone (13, 26 its operation twin; Nov 22, a player): flown at its owner's side by the owner's game, its place kept from the owner's
# movement updates like the Observer's. With escorts=True (bots "bots_shoot_escorts") it is a
# target in the air like the Observer: shot with no enemy in sight, and fought back when it has hit the bot.
ESCORT_TARGET_KINDS = frozenset({13, 26})


def placed_targets(is_enemy, walkers: bool = True, air: bool = False, escorts: bool = False) -> list[tuple]:
    """(object, drone, (x, y, z)) of every drone put down (8f 03 0x86) and
    still standing, (walkers) every walker up, (air) every Observer up and
    (escorts) every Escort Drone up, on a side is_enemy(side entity) says is an
    enemy."""
    up = []
    with _lock:
        for obj, o in _OBJ.items():
            kind = int(o.get("drone") or 0)
            ground = ((o.get("placed") and kind in PLACED_KINDS) or (walkers and kind in WALKER_KINDS)
                      or (air and kind in AIR_TARGET_KINDS) or (escorts and kind in ESCORT_TARGET_KINDS))
            if (not o.get("called") or not ground or o.get("destroyed") or o.get("hp", 1) <= 0
                    or len(o.get("last12") or b"") < 6):
                continue
            up.append((side_of(o), obj, int(o["drone"]),
                       tuple(float(v) for v in struct.unpack_from("<3h", o["last12"], 0))))
    return [(obj, drone, pos) for side, obj, drone, pos in up if side is not None and is_enemy(side)]


_DOWN_HELPERS: dict = {}      # who shot a drone down -> [(who else hurt it, share of its full HP)]


def _note_hurt(o: dict, who: int, lost: float) -> None:
    """Who took how much off a drone (for login_flow._drone_assists). Call with _lock held."""
    hurt = o.setdefault("hurt", {})
    hurt[who] = hurt.get(who, 0.0) + max(0.0, lost)
    if o["hp"] <= 0:
        full = float(DRONES[o["drone"]][2]) or 1.0
        _DOWN_HELPERS[who] = [(e, v / full) for e, v in hurt.items() if e != who and v > 0]


def take_down_helpers(shooter: int) -> list:
    """The others who hurt the drone `shooter` just shot down (read once)."""
    with _lock:
        return _DOWN_HELPERS.pop(shooter, [])


def bot_shot(shooter: int, obj: int, weapon: int, src, damage_for, on_down=None) -> list[bytes]:
    """A bot's bullet hit drone `obj`: what a player's C 97 would do
    (shot()), made here. damage_for(weapon, distance, drone index) gives the
    damage. Returns the messages for everyone (S 97, and at 0 HP the drone's
    end and on_down's)."""
    with _lock:
        o = _OBJ.get(obj)
        if (o is None or not o.get("called") or o.get("destroyed") or o.get("hp", 1) <= 0
                or side_of(o) == shooter or len(o.get("last12") or b"") < 6):
            return []
        pos = tuple(float(v) for v in struct.unpack_from("<3h", o["last12"], 0))
        d = [pos[i] - float(src[i]) for i in range(3)]
        dist = math.sqrt(sum(v * v for v in d)) or 1.0
        direction = tuple(v / dist for v in d)
        try:
            dmg = float(damage_for(weapon, dist, o["drone"]))
        except Exception:
            dmg = 0.0
        if not math.isfinite(dmg):
            dmg = 0.0
        before = o.get("hp", float(DRONES[o["drone"]][2]))
        o["hp"] = max(0.0, o.get("hp", float(DRONES[o["drone"]][2])) - max(dmg, 0.0))
        _note_hurt(o, shooter, before - o["hp"])
        hp = o["hp"]
        out = [b"\x97" + struct.pack("<I3f3ffIHI", obj, *pos, *direction, hp, shooter, weapon, 0)]
        down = None
        if hp <= 0:
            o["destroyed"] = True
            out += destroyed_msgs(obj, pos)
            out += _control_back(obj, o)
            down = (shooter, o["drone"], weapon, None)
    if down is not None and on_down is not None:
        try:
            out += on_down(*down)
        except Exception:
            pass
    return out


def position_of(obj: int):
    """A drone's last place (note_state), or None."""
    with _lock:
        o = _OBJ.get(obj)
        if not o or len(o.get("last12") or b"") < 6:
            return None
        return tuple(float(v) for v in struct.unpack_from("<3h", o["last12"], 0))


def side_of(o: dict):
    """Whose side a drone fights on: its owner's, or its hacker's."""
    return o.get("side", o.get("owner"))


def hack(obj: int, hacker: int, enemies=None) -> bool:
    """A Hacker took over an enemy drone: from now on it is on their side
    (shots from their team no longer hurt it, the old owner's team can shoot
    it down). True when it was taken."""
    with _lock:
        o = _OBJ.get(obj)
        if (o is None or o.get("drone") not in HACKABLE or not o.get("called") or o.get("destroyed")
                or o.get("hp", 1) <= 0):
            return False
        side = side_of(o)
        if side == hacker or (enemies is not None and not enemies(hacker, side)):
            return False
        o["side"] = hacker
        return True


def is_own_flytrap(obj: int, owner: int) -> bool:
    """Is `obj` a working Flytrap on `owner`'s side: theirs, or one they
    hacked? A hacked drone is run by its hacker's game, which reports its
    laser hits; ours took only its first owner's, so a hacked Flytrap never
    downed a grenade (Oct 30)."""
    o = _OBJ.get(obj)
    return bool(o and o.get("drone") == FLYTRAP and side_of(o) == owner and o.get("called")
                and not o.get("destroyed"))


def owner_of(obj: int):
    """The entity whose drone this is, or None (also once it is shot down)."""
    o = _OBJ.get(obj)
    return o.get("owner") if o and not o.get("destroyed") else None


def controller_of(obj: int):
    """The entity whose game runs this drone now: its owner, or the Hacker
    who took it over (None once it is shot down). In the official
    recordings the owner's game stopped sending anything about a drone the
    moment it was hacked (a player 41, 54, 55, 85: 47-130 messages before,
    none after): the hacker's game moves it, fires it and reports its end,
    and the kills are the hacker's. Ours took those only from the owner, so
    a hacked drone stood dead and F couldn't move it (Oct 27)."""
    o = _OBJ.get(obj)
    return side_of(o) if o and not o.get("destroyed") else None


def is_destroyed(obj: int) -> bool:
    o = _OBJ.get(obj)
    return bool(o and o.get("destroyed"))


def drone_of(obj: int):
    o = _OBJ.get(obj)
    return o.get("drone") if o else None


# ---------------------------------------------------------------------------
# Shooting drones down (Oct 23, the owner).
# The shooter's game reports a hit on someone else's drone (official, every
# C 97 named an enemy drone, 2,200 in the replays):
#   C 97 u32 shooter, u32 drone, u16 weapon, 3 f32 hit point, 3 f32
#        direction, 3 f32, f32 distance, ...
# and the server told everyone the drone's HP left:
#   S 97 u32 drone, 3 f32 hit point, 3 f32 direction, f32 HP left, u32
#        shooter, u16 weapon, u32 flags (0)
# At 0 HP: ChangeObjectState 99 01 <drone> 1 (destroyed) and ObjectActivate
# 8f <drone> <3 f32 position> <3 f32> f32 0, u8 0 (a player 1 03.rep, five
# drones shot down; HP from drone_info, e.g. Gorgon 1200 -> 1084.8 after one
# hit).
DRONE_HIT_PART = 1           # body hit rates: count a drone hit as a chest hit
# A LAWS's laser (gun 9107, "damage" 1.0 in gun_info, which came out as
# next to nothing) takes 100 HP off a drone per hit: official, 402 of the
# 425 LAWS hits on drones in 300 replays took exactly 100 (the rest were the
# last hit, on less than 100 left). Small drones (the blades, 10 HP) go down
# at the first hit; a Storm Shield (1600) takes 16. Ours took any drone down
# with one hit (Oct 30).
LASER_DAMAGE = {9107: 100.0}


def destroyed_msgs(obj: int, pos=(0.0, 0.0, 0.0), hp: float = 0.0) -> list[bytes]:
    """99 01 <drone> 1 and 8f <drone> <3 f32 where it is> <3 f32 rotation>
    f32 0, u8 0. The official 8f carried the drone's own last place and
    rotation (whole numbers: its owner's i16 state, e.g. a UAV at y 4000),
    never the shot's "from" point: ours used that point, the shooter's
    gun, so a UAV shot down dropped under the shooter and blew up there
    (Oct 24). pos is the fallback for a drone with no
    known place."""
    rot = (0.0, 0.0, 0.0)
    o = _OBJ.get(obj)
    last = o.get("last12") if o else None
    if last and len(last) >= 12:
        x, y, z, rp, ry, rr = struct.unpack_from("<3h3h", last, 0)
        pos = (float(x), float(y), float(z))
        rot = tuple(v * 360.0 / 65536.0 for v in (rp, ry, rr))
    return [b"\x99\x01" + struct.pack("<IIII", obj, 1, 0, _now_ms()),
            b"\x8f" + struct.pack("<I3f3ffB", obj, *pos, *rot, float(hp), 0)]


# Drones whose end the server decides: the walkers (drone_info controltype
# drive). The owner's game never reports a walker's end (no 8f 03 for any of
# the 68 Metal Reaper ends in the official replays, 14 of them the recording
# player's own); the official server ended it at its drone_info duration
# after its a1 (30.0 s for the Reaper): 99 01 <mech> 1, 8f <mech> <its last
# place and rotation> <f32 HP left> 00, then 9e <mech> <player> giving the
# driver back their soldier. Ours waited for a report that never came: the
# Reaper stood on the map for the rest of the match, with "Connect to drone"
# on it (Oct 27).
SERVER_ENDS = {14, 33, 37}


def duration_ends(now: float | None = None) -> list[bytes]:
    """Walkers whose time is up: their end, for everyone."""
    now = time.monotonic() if now is None else now
    out = []
    with _lock:
        for obj, o in list(_OBJ.items()):
            if (o.get("drone") not in SERVER_ENDS or not o.get("called") or o.get("destroyed")
                    or o.get("plane_of") or "called_at" not in o):
                continue
            if now - o["called_at"] < duration_s(o):
                continue
            hp = float(o.get("hp", DRONES[o["drone"]][2]))
            fallback = (0.0, 0.0, 0.0)
            call = o.get("call_pos")
            if call and len(call) >= 6:
                fallback = tuple(float(v) for v in struct.unpack_from("<3h", call, 0))
            o["destroyed"] = True
            out += destroyed_msgs(obj, fallback, hp)
            out += _control_back(obj, o)
            _OBJ.pop(obj, None)
        out += _overdue_ends(now)
    return out


# A drone whose end never came (Oct 31: an enemy LAWS on
# Mart). One player's
# LAWS (0x47a8) ran its 60 s; the only end report came from another
# player's game, which the server rightly doesn't take, and the
# owner's never came, so it stayed on everyone's map for the rest of the
# match. Any drone still up OVERDUE_SECONDS past its time is ended by the
# server, the way its owner's report would have been answered (99 01 + 8f
# for the ones that end with a blast, b8 for the rest). Walkers are
# SERVER_ENDS above; endless ones (duration over 10 minutes) are left alone.
OVERDUE_SECONDS = 8.0
CARRIER_TYPES = frozenset(CARRIER.values())


def _overdue_ends(now: float) -> list[bytes]:
    out = []
    for obj, o in list(_OBJ.items()):
        if (o.get("drone") in SERVER_ENDS or not o.get("called") or o.get("destroyed")
                or o.get("plane_of") or "called_at" not in o or o.get("drone") not in DRONES
                or o.get("drone") in CARRIER_TYPES or o.get("carrier") is not None):
            continue                 # the Orca carriers come and go with their walker
        dur = duration_s(o)
        if dur <= 0 or dur > 600 or now - o["called_at"] < dur + OVERDUE_SECONDS:
            continue
        hp = float(o.get("hp", DRONES[o["drone"]][2]))
        o["destroyed"] = True
        if o["drone"] in END_WITH_BLAST:
            fallback = (0.0, 0.0, 0.0)
            call = o.get("call_pos")
            if call and len(call) >= 6:
                fallback = tuple(float(v) for v in struct.unpack_from("<3h", call, 0))
            out += destroyed_msgs(obj, fallback, hp)
        else:
            out.append(b"\xb8" + struct.pack("<IBf", obj, 3, hp))
        out += _control_back(obj, o)
        _OBJ.pop(obj, None)
        OVERDUE_LOG.append((obj, o["drone"], o.get("owner")))
        del OVERDUE_LOG[:-50]
    return out


OVERDUE_LOG: list = []


def end_all() -> list[bytes]:
    """The match is over: a player driving a walker gets their soldier back,
    for everyone, before the result screen (99 01 / 8f for the walker, then
    9e <mech> <driver>). Ours had sent 3b 0e with the player still in the
    Reaper: the end overlay came without its Victory or Defeat text (Nov 2). A second call finds nothing.

    Every other drone is left as it is, as the official server did: of 776
    drones still up at the end of official matches (Nov 5, all replays),
    none got a 99 01 / 8f or b8 from the end itself, 96 Spy drones among
    them. The 40.rep end this came from had the Reaper's own 30 s running
    out at that moment (29.8 s after its a1); the two other 8fs there were
    thrown objects. Ours blew up every live drone: on Nov 4 a Free For All
    winner's Spy drone (follow, not driven) got 99 01 + 8f right before
    3b 0e, and after the final killcam both players sat on a dark screen
    until they left (a player, Island): the likely cause."""
    out = []
    with _lock:
        for obj, o in list(_OBJ.items()):
            if not o.get("called") or o.get("destroyed") or o.get("plane_of"):
                continue
            if o.get("drone") not in SERVER_ENDS or not o.get("controlled"):
                continue
            hp = float(o.get("hp", DRONES.get(o.get("drone"), (0, 0, 0))[2]))
            fallback = (0.0, 0.0, 0.0)
            call = o.get("call_pos")
            if call and len(call) >= 6:
                fallback = tuple(float(v) for v in struct.unpack_from("<3h", call, 0))
            o["destroyed"] = True
            out += destroyed_msgs(obj, fallback, hp)
            out += _control_back(obj, o)
            _OBJ.pop(obj, None)
    return out


def _finite(*vals) -> bool:
    return all(math.isfinite(v) for v in vals)


# RewardInfo points for shooting a drone down (official cd 25/35 after the
# shooter's C 97, 851 replays). Drones not seen there: by their call cost.
DOWN_POINTS = {1: 50, 3: 50, 4: 50, 5: 50, 17: 50, 20: 50, 7: 100, 8: 100, 9: 100, 15: 100,
               11: 200, 12: 200, 19: 200, 34: 200, 35: 200}


def down_points(drone: int) -> int:
    if drone in DOWN_POINTS:
        return DOWN_POINTS[drone]
    cost = DRONES.get(drone, (0, 0))[1]
    return 200 if cost >= 2200 else 100 if cost >= 1300 else 50


def shot(payload: bytes, damage_of, sender: int | None = None, enemies=None, on_down=None,
         damage_for=None) -> list[bytes]:
    """Client C 97: a player hit a drone. damage_of(weapon, distance) gives
    the damage (damage_for(weapon, distance, drone index), when given, in
    its place); sender is the entity of the player who sent it (the shooter
    field must be them) and enemies(a, b) says whether two entities are on
    opposite sides. on_down(shooter, drone, weapon, by) -> messages, when it
    goes down (by: the shooter's own drone that shot it, e.g. a LAWS).
    Returns the messages for everyone."""
    if len(payload) < 51:
        return []
    shooter, obj, weapon = struct.unpack_from("<IIH", payload, 1)
    pos = struct.unpack_from("<3f", payload, 11)
    direction = struct.unpack_from("<3f", payload, 23)
    dist = struct.unpack_from("<f", payload, 47)[0]
    if not _finite(dist, *pos, *direction):
        return []
    with _lock:
        # a player's own entity can't name one of their drones: entity and
        # object ids come from separate counters that meet after hours of play
        mine = _OBJ.get(shooter) if shooter != sender else None
        if mine is not None:
            # the owner's LAWS / Flytrap shooting (22.rep: C 97 <LAWS>
            # <enemy blade> 9107; the S 97 named the LAWS's owner)
            if (mine.get("destroyed") or (sender is not None and side_of(mine) != sender)
                    or not may_fire(mine["drone"], weapon)):
                return []
            shooter = side_of(mine)
        elif sender is not None and shooter != sender:
            return []
        o = _OBJ.get(obj)
        if o is None or not o.get("called") or side_of(o) == shooter or o.get("hp", 1) <= 0:
            return []
        if enemies is not None and not enemies(shooter, side_of(o)):
            return []
        try:
            dmg = float(damage_for(weapon, dist, o["drone"]) if damage_for is not None
                        else damage_of(weapon, dist))
        except Exception:
            dmg = 0.0
        if not math.isfinite(dmg):
            dmg = 0.0
        if mine is not None and weapon in LASER_DAMAGE and weapon in DRONE_WEAPONS.get(mine["drone"], ()):
            dmg = LASER_DAMAGE[weapon]       # only a drone whose own gun it is (the LAWS)
        before = o.get("hp", float(DRONES[o["drone"]][2]))
        o["hp"] = max(0.0, o.get("hp", float(DRONES[o["drone"]][2])) - max(dmg, 0.0))
        _note_hurt(o, shooter, before - o["hp"])
        hp = o["hp"]
        out = [b"\x97" + struct.pack("<I3f3ffIHI", obj, *pos, *direction, hp, shooter, weapon, 0)]
        if hp <= 0:
            o["destroyed"] = True
            out += destroyed_msgs(obj, pos)
            out += _control_back(obj, o)
            down = (shooter, o["drone"], weapon, mine["drone"] if mine is not None else None)
        else:
            down = None
    if down is not None and on_down is not None:
        try:
            out += on_down(*down)        # outside the lock: it takes the bots' lock
        except Exception:
            pass
    return out


# A drone's HP going back up (Nov 19, Tower). Each S 97 is worked out under _lock, but it goes out after the
# lock, and a match's players are each handled on a thread of their own (the
# bots on another): two hits a moment apart (A: 800 -> 700, B: 700 -> 600)
# could reach someone as 600 then 700, the bar back up by a hit. fresh_hp
# puts the drone's HP now in an S 97 about to go out when it is lower, so
# what each player gets never goes back up (login_flow._push_tcp, match
# setting "drone_hp_in_order").
S97_LEN = 43
S97_HP_AT = 29


def fresh_hp(msg: bytes) -> bytes:
    """S 97 <drone> ... <f32 HP left> ...: with the drone's HP now in it when
    that is lower; anything else (another message, an object that isn't a
    drone) as it is."""
    if len(msg) != S97_LEN or msg[:1] != b"\x97":
        return msg
    obj = struct.unpack_from("<I", msg, 1)[0]
    with _lock:
        o = _OBJ.get(obj)
        now_hp = o.get("hp") if o is not None else None
    if now_hp is None:
        return msg
    sent = struct.unpack_from("<f", msg, S97_HP_AT)[0]
    if not (float(now_hp) < sent):
        return msg
    return msg[:S97_HP_AT] + struct.pack("<f", float(now_hp)) + msg[S97_HP_AT + 4:]



# Blasts on drones (Oct 26). The official server worked a blast out against the drones around
# it too, as against the people: S 97 <drone> <3 f32 where the drone is>
# <3 f32 direction from the blast> <f32 HP left> <u32 thrower> <u16 weapon>
# <u32 8> (the 8 marks blast damage; a bullet's 97 has 0), and the drone went
# down at 0 HP. In the replays: incendiary 2,283 such hits, frag 1,844, flash
# 1,104, Striker 967, M320 630, Semtex 607, the drone Minigun 443, Zeus 287,
# Wolverine 269, EMP MSGL 102, EMP grenade 21. Ours never hurt a drone with a
# blast. The game's hit table (hittype_damage_info.xml, material drone_d)
# multiplies EMP damage by 100 on a drone: an EMP grenade (8 near, 3 out to
# 7.5 m) takes 800 / 300 HP, which is what the official ones did (an 800 HP
# drone left at 500, 0 for the smaller ones). Worked out from the official
# hits (HP lost / the weapon's full damage, 5,500 blast hits): EMP x100 on
# every drone, flash, stun and tear gas x1.4 (the table's bullet rate),
# frags, rockets and fire x1.
BLAST_DRONE_RATE = {"emp": 100.0, "laser": 100.0, "flash": 1.4, "stun": 1.4, "gas": 1.4}


def blast_candidates():
    """(object, side (owner, or hacker), drone, (x, y, z)) of every drone up
    with a known place."""
    out = []
    with _lock:
        for obj, o in _OBJ.items():
            last = o.get("last12")
            if not o.get("called") or o.get("destroyed") or o.get("hp", 1) <= 0 or not last or len(last) < 6:
                continue
            out.append((obj, side_of(o), o.get("drone"), tuple(float(v) for v in struct.unpack_from("<3h", last, 0))))
    return out


def blast_hit(obj: int, thrower: int, weapon: int, at, damage: float, kind: str | None = None):
    """A blast took `damage` (before the drone's own rate for `kind`) off
    drone `obj`. Returns (messages for everyone, down) where down is
    (thrower, drone, weapon, None) when it went down, else None."""
    rate = BLAST_DRONE_RATE.get(kind or "", 1.0)
    with _lock:
        o = _OBJ.get(obj)
        if o is None or not o.get("called") or o.get("destroyed") or o.get("hp", 1) <= 0:
            return [], None
        last = o.get("last12") or b""
        if len(last) < 6:
            return [], None
        pos = tuple(float(v) for v in struct.unpack_from("<3h", last, 0))
        d = [pos[i] - float(at[i]) for i in range(3)]
        n = math.sqrt(sum(v * v for v in d)) or 1.0
        u = tuple(v / n for v in d)
        dmg = max(0.0, float(damage) * rate)
        if not math.isfinite(dmg):
            return [], None
        before = o.get("hp", float(DRONES[o["drone"]][2]))
        o["hp"] = max(0.0, o.get("hp", float(DRONES[o["drone"]][2])) - dmg)
        _note_hurt(o, thrower, before - o["hp"])
        hp = o["hp"]
        out = [b"\x97" + struct.pack("<I3f3ffIHI", obj, *pos, *u, hp, thrower, weapon, 8)]
        down = None
        if hp <= 0:
            o["destroyed"] = True
            out += destroyed_msgs(obj, pos)
            out += _control_back(obj, o)
            down = (thrower, o["drone"], weapon, None)
    return out, down

# Drones that blow themselves up (drone_info launchtype "use", explosive gun):
# blade 8, firefly 17, crawler 20, bomber 40. The owner's game reports the
# end, 8f <drone> 03 ... with where it went off (f32 x 3 at +32, then a
# direction); the official server answered 99 01 <drone> 1, the kill(s) with
# the drone's gun and the drone as the object, 8f <drone> <position>
# <direction> f32 10, u8 0, and Attack bf to the people caught in it (2,000
# kills in the replays, a player 1 03.rep's blade: 175 damage from 9111).
KAMIKAZE = {8, 17, 20, 40}
KAMIKAZE_GUNS = {DRONES[d][0]: d for d in KAMIKAZE}      # 9111 Blade, 9105 Firefly, 9102 Crawler, 9140 Bomber


def left_behind(owner: int) -> list:
    """A player coming back to life: their Crawlers still out go off where
    they are, as blow_up would have had them (one tuple each). Official, a
    Crawler outlived its owner only for the rest of its 5 s and went off
    where it stood (63.rep: the owner died 2.3 s after the call, their game
    reported its time up 2.7 s later, the server answered 99 01 <crawler> 6
    with no target, then 99 01 1 and 8f there). Ours respawns sooner, and
    the Crawler, renamed to the new life with the rest (rekey), went off
    under its owner after the respawn (Nov 4: it stood still until it blew up under them)."""
    out = []
    with _lock:
        for obj, o in list(_OBJ.items()):
            if (o.get("owner") != owner or o.get("drone") != CRAWLER or not o.get("called")
                    or o.get("destroyed") or o.get("plane_of")):
                continue
            where = o.get("last12") or o.get("call_pos")
            _OBJ.pop(obj, None)
            if not where or len(where) < 6:
                out.append((owner, DRONES[CRAWLER][0], obj, None,
                            [b"\xb8" + struct.pack("<IBf", obj, 3, 0.0)]))
                continue
            pos = tuple(float(v) for v in struct.unpack_from("<3h", where, 0))
            out.append((owner, DRONES[CRAWLER][0], obj, pos,
                        [b"\x99\x01" + struct.pack("<IIII", obj, 1, 0, _now_ms()),
                         b"\x8f" + struct.pack("<I3f3ffB", obj, *pos, 0.0, 0.0, 0.0, 10.0, 0)]))
    return out


# Drones put down by hand (the owner carries them with "Deploy" on screen
# until its 8f 0x86): the ones the official owners' games placed (253
# replays: 9, 15, 19 Sentry, 34 Flytrap, 35 RWLC).
DEPLOYED = (9, 15, 19, 34, 35)


def unplaced_left_behind(owner: int, refund: bool = False) -> list[bytes]:
    """A player coming back to life: a deployable the last life was still
    carrying, never put down, ends (b8 <drone> 03 <f32 0>, to all). Officially
    it stayed with the dead character (nothing at the death); ours renamed it
    to the new life with the rest (rekey), and the new character came back
    with it, glitched (Nov 6)."""
    out = []
    with _lock:
        for obj, o in list(_OBJ.items()):
            if (o.get("owner") != owner or o.get("drone") not in DEPLOYED or not o.get("called")
                    or o.get("placed") or o.get("destroyed") or o.get("plane_of")):
                continue
            _OBJ.pop(obj, None)
            out.append(b"\xb8" + struct.pack("<IBf", obj, 3, 0.0))
            # (Nov 23) refund: its slot is unused again in this cycle (the respawn's
            # DronePacket then shows it ready, its points still there); a cycle already started over keeps as is
            st = _P.get(owner)
            slot = o.get("slot")
            if refund and st is not None and slot is not None and 0 <= int(slot) < 3 and st["used"][int(slot)]:
                st["used"][int(slot)] = False
                st.get("drops", {}).pop(int(slot), None)
                if o.get("was_granted"):
                    st.setdefault("granted", set()).add(int(slot))      # never put down: still free
    return out


# How a self-destructing drone's flight ended, for the log (Nov 11; their clip: the Blade sat at
# the ceiling ~0.4 s before it went off). The server answers the owner's
# 8f 03 within 1-23 ms (a test export), as official did (median 19 ms, 133
# own Blades), and the owner's states (4, 5, 6, 7) come at official
# intervals; what the export lacked is whether the drone had stopped moving
# before its owner's game reported the end. KAMIKAZE_MOVE_UNITS: the change
# in the 84's i16 position that counts as moving.
KAMIKAZE_MOVE_UNITS = 3


def _note_moved(o: dict, new12: bytes, now: float) -> None:
    old = o.get("last12") or b""
    if len(old) < 6 or len(new12) < 6:
        o["moved_at"] = now
        return
    a, b = struct.unpack_from("<3h", old, 0), struct.unpack_from("<3h", new12, 0)
    if max(abs(x - y) for x, y in zip(a, b)) > KAMIKAZE_MOVE_UNITS:
        o["moved_at"] = now
        o["flown"] = True
        o["still_updates"] = 0
    else:
        o["still_updates"] = o.get("still_updates", 0) + 1
    o["updates"] = o.get("updates", 0) + 1
    o["last_update_at"] = now


# A Blade that stops goes off (Nov 11; their clip: launched indoors, it sat at the ceiling ~0.4 s before
# their game reported the end). Official own Blades went off 5 ms (median)
# after their last move. stalled: a Blade that has flown (and been
# reported flying, STALL_AFTER_STATE) and whose owner's
# updates showed it in the same place (KAMIKAZE_MOVE_UNITS) STALL_UPDATES
# times and for STALL_SECONDS goes off there, as blow_up would have had it:
# 99 01 <drone> 1, its blast, 8f <drone> <place> (direction 0, f32 10, 0).
# The owner's own 8f 03 after that finds no drone and gets no answer (as
# for a drone the server ended). match_settings "blade_stall_boom" (off
# unless set).
# Nov 12 (a player's !mark 15 on Dam, 'lagged blade drone'; the test server): 9 of their 12 Blades were launched into a wall or ceiling a
# metre away, so their game never reported them flying (no 99 01 <blade> 4)
# and the rule above never fired: each sat still ~0.85 s (721-901 ms) and
# went off when their game gave up on it, 1.02 s after the launch. Without
# the report (need_state False, match_settings "blade_stall_need_state"
# false by default): in 202 official own Blades that rule never fired before
# the state-4 report (it fired at the real end in 39, and 0.27-0.57 s in
# three that stopped early and went off at 1.00 s, as ours do).
STALL_DRONES = {8}
STALL_AFTER_STATE = 4      # its owner's game has reported it flying (99 01 <blade> 4, ~0.18 s after the d1)
STALL_UPDATES = 2
STALL_SECONDS = 0.06


def stalled(entity: int, now: float | None = None, need_state: bool = True) -> list:
    """(owner, drone gun, object, position, messages) of this player's
    Blades that stopped in flight (above). They are gone. need_state: only
    once its owner's game has reported it flying (STALL_AFTER_STATE)."""
    now = time.monotonic() if now is None else now
    out = []
    with _lock:
        for obj, o in list(_OBJ.items()):
            if (o.get("drone") not in STALL_DRONES or not o.get("called") or o.get("destroyed")
                    or side_of(o) != entity or not o.get("flown")
                    or (need_state and not any(st >= STALL_AFTER_STATE for st, _ms in o.get("state_times") or ()))
                    or o.get("still_updates", 0) < STALL_UPDATES
                    or now - o.get("moved_at", now) < STALL_SECONDS
                    or len(o.get("last12") or b"") < 6):
                continue
            _OBJ.pop(obj, None)
            pos = tuple(float(v) for v in struct.unpack_from("<3h", o["last12"], 0))
            out.append((o["owner"], DRONES[o["drone"]][0], obj, pos,
                        [b"\x99\x01" + struct.pack("<IIII", obj, 1, 0, _now_ms()),
                         b"\x8f" + struct.pack("<I3f3ffB", obj, *pos, 0.0, 0.0, 0.0, 10.0, 0)]))
    return out


# A Blade on top of an enemy (Dec 9): the owner's game sets its Blade off when it touches someone in ITS view, where every other player
# is shown where they were a ping ago; the victim's game showed the Blade reach them and fly on. With match_settings
# "blade_contact_boom" (a radius in game units, cm) a Blade whose latest place (the owner's 84)
# is within that radius of an enemy's body (the server's newest position: feet to CONTACT_HEIGHT above) goes off
# there, as blade_stall_boom's stopped Blades do.
CONTACT_HEIGHT = 190.0
CONTACT_BELOW = 40.0


def contact(entity: int, targets, radius: float) -> list:
    """(owner, drone gun, object, position, messages) of this player's flying Blades within radius (horizontal)
    of one of targets [(entity, (x, y, z) feet)] and from CONTACT_BELOW under the feet to CONTACT_HEIGHT above
    them (y is up). They are gone."""
    out = []
    if not targets or radius <= 0:
        return out
    with _lock:
        for obj, o in list(_OBJ.items()):
            if (o.get("drone") not in STALL_DRONES or not o.get("called") or o.get("destroyed")
                    or side_of(o) != entity or not o.get("flown") or len(o.get("last12") or b"") < 6):
                continue
            pos = tuple(float(v) for v in struct.unpack_from("<3h", o["last12"], 0))
            hit = False
            for _ent, tp in targets:
                try:
                    dx, dz = pos[0] - float(tp[0]), pos[2] - float(tp[2])
                    dy = pos[1] - float(tp[1])
                except (TypeError, ValueError, IndexError):
                    continue
                if dx * dx + dz * dz <= radius * radius and -CONTACT_BELOW <= dy <= CONTACT_HEIGHT:
                    hit = True
                    break
            if not hit:
                continue
            _OBJ.pop(obj, None)
            out.append((o["owner"], DRONES[o["drone"]][0], obj, pos,
                        [b"\x99\x01" + struct.pack("<IIII", obj, 1, 0, _now_ms()),
                         b"\x8f" + struct.pack("<I3f3ffB", obj, *pos, 0.0, 0.0, 0.0, 10.0, 0)]))
    return out


def boom_info(payload: bytes, now: float | None = None):
    """For a self-destructing drone's 8f 03 (before blow_up takes the drone
    away): {"drone", "flight_ms", "still_ms", "since_update_ms", "updates",
    "states", "dist"} or None."""
    if len(payload) < 44 or payload[5] != 3:
        return None
    now = time.monotonic() if now is None else now
    obj = struct.unpack_from("<I", payload, 1)[0]
    with _lock:
        o = _OBJ.get(obj)
        if o is None or o.get("drone") not in KAMIKAZE or o.get("destroyed"):
            return None
        info = {"drone": o.get("drone"),
                "flight_ms": int((now - o.get("called_at", now)) * 1000),
                "updates": int(o.get("updates", 0)),
                "states": list(o.get("state_times") or [])}
        if o.get("moved_at") is not None:
            info["still_ms"] = int((now - o["moved_at"]) * 1000)
        if o.get("last_update_at") is not None:
            info["since_update_ms"] = int((now - o["last_update_at"]) * 1000)
        last = o.get("last12") or b""
    if len(last) >= 6:
        try:
            px, py, pz = struct.unpack_from("<3f", payload, 32)
            lx, ly, lz = struct.unpack_from("<3h", last, 0)
            info["dist"] = round(((px - lx) ** 2 + (py - ly) ** 2 + (pz - lz) ** 2) ** 0.5, 1)
        except (struct.error, OverflowError, ValueError):
            pass
    return info


def blow_up(payload: bytes, sender: int | None = None):
    """Client 8f 03 for a self-destructing drone, from its owner (sender):
    (owner, drone gun, drone object, position, messages for everyone) or
    None. The drone is gone."""
    if len(payload) < 56 or payload[5] != 3:
        return None
    obj = struct.unpack_from("<I", payload, 1)[0]
    pos = struct.unpack_from("<3f", payload, 32)
    direction = struct.unpack_from("<3f", payload, 44)
    if not _finite(*pos, *direction):
        return None
    with _lock:
        o = _OBJ.get(obj)
        if (o is None or o.get("drone") not in KAMIKAZE or o.get("destroyed")
                or (sender is not None and side_of(o) != sender)):
            return None
        _OBJ.pop(obj, None)
    msgs = [b"\x99\x01" + struct.pack("<IIII", obj, 1, 0, _now_ms()),
            b"\x8f" + struct.pack("<I3f3ffB", obj, *pos, *direction, 10.0, 0)]
    return o["owner"], DRONES[o["drone"]][0], obj, pos, msgs


# Drones that fire shells (Hellbird 11, Zeus 12, ...): the owner's game sends
#   C 96 u32 drone, u16 weapon, 3 f32 from, 3 f32 to, 3 f32 direction,
#        16 bytes, u32 5000
# and the official server made each shell an object, told everyone with
#   S 9b u16 weapon, u32 shell, the same 52 bytes, u8 1, u32 5000, u32 drone,
#        u16 0
# The owner's game then reports where the shell went off (8f <shell> 00 ...,
# like a grenade) and the server answered 99 01 <shell> 1, 8f <shell> <3 f32>
# ... and the damage (30.rep Hellbird: 9115, kills name the owner and, as
# the second killer, the drone).
# drone_info weapon1index / weapon2index: the guns a drone may fire
DRONE_WEAPONS = {6: (9110,), 11: (9115,), 12: (9106,), 13: (9112,), 14: (9101, 9100), 15: (9107,),
                 21: (9101, 9100), 24: (9103,), 26: (9112,), 31: (9120,), 32: (9101,),
                 33: (9101, 9100), 34: (9118,), 35: (9119,), 39: (9112,), 100: (9116,)}


def may_fire(drone: int, weapon: int) -> bool:
    guns = DRONE_WEAPONS.get(drone)
    return weapon in guns if guns else 9100 <= weapon < 9200


def shell(payload: bytes, new_object, sender: int | None = None):
    """Client C 96 from the drone's owner (sender): (owner, weapon, drone,
    shell object, S 9b) or None."""
    if len(payload) < 63:
        return None
    obj, weapon = struct.unpack_from("<IH", payload, 1)
    with _lock:
        o = _OBJ.get(obj)
        if (o is None or o.get("destroyed") or not o.get("called")
                or (sender is not None and side_of(o) != sender) or not may_fire(o["drone"], weapon)):
            return None
        owner = side_of(o)
        o.setdefault("fired_at", time.monotonic())      # its first shot (bots: ZEUS_WAITS_FOR_FIRE)
    shell_obj = new_object()
    body = payload[7:59]
    fuse = struct.unpack_from("<I", payload, 59)[0]
    msg = (b"\x9b" + struct.pack("<HI", weapon, shell_obj) + body + b"\x01"
           + struct.pack("<II", fuse, obj) + b"\x00\x00")
    return owner, weapon, obj, shell_obj, msg
