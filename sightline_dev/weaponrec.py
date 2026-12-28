# SPDX-License-Identifier: AGPL-3.0-only
"""Weapon records (Records > Weapons, Oct 26).

The game keeps a gun's record on its inventory items: the 96-byte block in
every AddCharacterItem B7 record (item +0x60). The Weapons view (0x140214E00)
adds up the blocks of all the items of one gun (its skins too) and shows:
kills, deaths, assists, KDA, play time, accuracy (hits / shots), aimed and
hip-fire shares and hit rates, and the hits by body part. Official servers
sent the guns used again after every match with the new totals (all 1,138
replays: B7 right after the match, e.g. a DSR-1 skin 378 -> 2,144 shots).

Block, 24 u32 (official records decoded against the view's code):
   0-6   hits by body part: head, neck, chest, stomach, upper arm, leg,
         lower arm (Attack part numbers 0-6, bots.PART_NAMES)
   7-13  the same for aimed (ADS) shots
   14    shots fired, 15 aimed shots
   16    kills, 17 deaths, 18 assists
   19-20 drones only: calls and total score (16 is the drone's kills)
   21    f32 hip-fire hits' average distance (cm), 22 f32 the aimed ones'
   23    seconds with the gun in hand

What the server can see: every shot (WeaponFire F1 of the gun in hand),
every hit with its body part and distance (HitInfo 90), kills, deaths and
assists. Whether a shot was aimed isn't in any of those messages, so every
shot counted as hip fire (the aimed share showed 0 %). Trial (Dec 17, match
setting "aim_records", off by default): a shot or hit while the player's own
movement state says "aiming" (login_flow.aim_now) counts as aimed too:
words 7-13 and 15 are the aimed subset of 0-6 and 14 (the view shows hip
fire as total minus aimed), 22 the aimed hits' average distance and 21 then
the rest's (the view's "aim_nomal" / "not_aim_nomal").

A match's numbers gather here per account and go into the progress state
(st["weapon_rec"][gun]) with the match award (progress.apply_match).
"""
from __future__ import annotations

import struct
import threading
import time

from . import matchstate

PARTS = 7
BLOCK_SIZE = 96
MAX_HOLD_SECONDS = 600.0      # one stretch with a gun in hand counts at most this long
FIELDS = ("hits", "shots", "kills", "deaths", "assists", "headshots", "dist", "dist_n", "seconds")
AIMED_FIELDS = ("aimed_hits", "aimed_shots", "adist", "adist_n")    # the aimed subset (aim_records)

# kept across a hot reload (a match under way keeps its numbers)
_KEPT = matchstate.__dict__.setdefault("WEAPONREC_STATE", {"lock": threading.RLock(), "match": {}, "hold": {}})
_lock = _KEPT["lock"]
_match: dict = _KEPT["match"]     # account -> {gun: row}
_hold: dict = _KEPT["hold"]       # account -> (gun, monotonic since)
_landed: set = _KEPT.setdefault("landed", set())  # (account, gun) whose next shot has its hit already (hit, shot)
_drones: dict = _KEPT.setdefault("drones", {})   # account -> {drone: {"calls", "kills", "score"}}


def _row(aid: int, gun: int) -> dict:
    guns = _match.setdefault(int(aid), {})
    row = guns.get(int(gun))
    if row is None:
        row = guns[int(gun)] = {"hits": [0] * PARTS, "shots": 0, "kills": 0, "deaths": 0, "assists": 0,
                                "headshots": 0, "dist": 0.0, "dist_n": 0, "seconds": 0.0,
                                "aimed_hits": [0] * PARTS, "aimed_shots": 0, "adist": 0.0, "adist_n": 0}
    return row


def _flush(aid: int, now: float) -> None:
    held = _hold.pop(int(aid), None)
    if held is not None:
        gun, since = held
        _row(aid, gun)["seconds"] += max(0.0, min(now - since, MAX_HOLD_SECONDS))


def hold(aid: int, gun, now: float | None = None) -> None:
    """The gun the player has in hand from now on (None: none, e.g. dead)."""
    now = time.monotonic() if now is None else now
    with _lock:
        _flush(aid, now)
        if gun is not None:
            _hold[int(aid)] = (int(gun), now)


def shot(aid: int, gun: int, now: float | None = None, aimed: bool = False) -> None:
    with _lock:
        row = _row(aid, gun)
        row["shots"] += 1
        _landed.discard((int(aid), int(gun)))
        if aimed:
            row["aimed_shots"] += 1
        if int(aid) not in _hold:
            _hold[int(aid)] = (int(gun), time.monotonic() if now is None else now)


def hit(aid: int, gun: int, part: int, dist: float = 0.0, aimed: bool = False) -> None:
    """One hit; at most one per shot counted: a shotgun's pellets, or a bullet through two enemies, hit as one.
    (Dec 26, a tester) The game sends a shot's hits before the shot itself (6,603 of 6,607
    in the official recordings), and only the match's total was held to the shots: a shotgun's other pellets filled up
    the misses before them (a recorded match: 23 of 61 shots hit, counted as 60), and the hit of a gun that hadn't
    missed yet was lost."""
    with _lock:
        row = _row(aid, gun)
        if (int(aid), int(gun)) in _landed:
            return
        _landed.add((int(aid), int(gun)))
        if 0 <= part < PARTS:
            row["hits"][part] += 1
            if aimed:
                row["aimed_hits"][part] += 1
        if dist and 0.0 < dist < 1e6:
            row["dist"] += float(dist)
            row["dist_n"] += 1
            if aimed:
                row["adist"] += float(dist)
                row["adist_n"] += 1


def kill(aid: int, gun: int, headshot: bool = False) -> None:
    with _lock:
        row = _row(aid, gun)
        row["kills"] += 1
        row["headshots"] += 1 if headshot else 0


def death(aid: int, gun, now: float | None = None) -> None:
    with _lock:
        if gun is not None:
            _row(aid, gun)["deaths"] += 1
        _flush(aid, time.monotonic() if now is None else now)


def assist(aid: int, gun) -> None:
    if gun is None:
        return
    with _lock:
        _row(aid, gun)["assists"] += 1


def take(aid: int, now: float | None = None) -> dict:
    """This match's numbers for the account ({str gun: row}), cleared."""
    with _lock:
        _flush(aid, time.monotonic() if now is None else now)
        guns = _match.pop(int(aid), {})
        _forget_landed(aid)
    out = {}
    for gun, row in guns.items():
        r = dict(row, hits=list(row["hits"]), aimed_hits=list(row["aimed_hits"]), seconds=int(round(row["seconds"])))
        # the match can end between a hit and its shot: a shot that hit was fired
        r["aimed_shots"] = max(r["aimed_shots"], sum(r["aimed_hits"]))
        r["shots"] = max(r["shots"], sum(r["hits"]), r["aimed_shots"])
        if not (r["aimed_shots"] or any(r["aimed_hits"])):
            for k in AIMED_FIELDS:
                r.pop(k, None)           # nothing aimed (aim_records off): the rows go out as before
        if r["shots"] or any(r["hits"]) or r["kills"] or r["deaths"] or r["assists"] or r["seconds"]:
            out[str(gun)] = r
    return out


def _forget_landed(aid: int) -> None:
    for k in [k for k in _landed if k[0] == int(aid)]:
        _landed.discard(k)


def drop(aid: int) -> None:
    with _lock:
        _forget_landed(aid)
        _match.pop(int(aid), None)
        _hold.pop(int(aid), None)
        _drones.pop(int(aid), None)


# ---------------------------------------------------------------- drones
# Records > Drones (Oct 26, the owner). The
# view (0x14017c040) lists the drone items of the inventory (item type 3,
# tactical or offensive tab) and reads each one's block at item +0x60:
# u32 16 = kills (item +0xa0, "kill_count"), 19 = calls (+0xac,
# "call_count"), 20 = total score (+0xb0, "total_score"; the view shows
# score per call too). The official blocks also carry u32 14 = 2 x calls in
# all 331 drone blocks of the recordings (Dec 18), and u32 23
# a time of their own (not known, left 0); the view doesn't show either.
DRONE_FIELDS = ("calls", "kills", "score")


def _drone_row(aid: int, drone: int) -> dict:
    rows = _drones.setdefault(int(aid), {})
    return rows.setdefault(int(drone), {"calls": 0, "kills": 0, "score": 0})


def drone_call(aid: int, drone: int, uid: int = 0) -> None:
    with _lock:
        row = _drone_row(aid, drone)
        row["calls"] += 1
        if uid:
            row["uid"] = int(uid)          # the drone item the record shows on


def drone_kill(aid: int, drone: int, points: int = 0) -> None:
    with _lock:
        row = _drone_row(aid, drone)
        row["kills"] += 1
        row["score"] += max(0, int(points))


def drone_points(aid: int, drone: int, points: int) -> None:
    with _lock:
        _drone_row(aid, drone)["score"] += max(0, int(points))


def take_drones(aid: int) -> dict:
    """This match's drone numbers for the account ({str drone: row}), cleared."""
    with _lock:
        rows = _drones.pop(int(aid), {})
    return {str(d): dict(r) for d, r in rows.items() if any(r.get(k) for k in DRONE_FIELDS)}


def merge_drones(st: dict, match: dict | None) -> list:
    """Add a match's drone numbers to st["drone_rec"]; the drones that changed."""
    if not match:
        return []
    recs = st.setdefault("drone_rec", {})
    changed = []
    for drone, row in match.items():
        try:
            key = str(int(drone))
        except (TypeError, ValueError):
            continue
        if not isinstance(row, dict):
            continue
        rec = recs.setdefault(key, {"calls": 0, "kills": 0, "score": 0})
        for k in DRONE_FIELDS:
            rec[k] = _int(rec.get(k, 0)) + _int(row.get(k, 0), 1000000)
        if _int(row.get("uid", 0)):
            rec["uid"] = _int(row["uid"], 1 << 62)
        changed.append(int(key))
    return sorted(changed)


def drone_block(rec: dict | None) -> bytes:
    """The 96-byte block of a drone item: kills, calls and total score (and
    u32 14 = 2 x calls, as the official blocks had it)."""
    out = bytearray(BLOCK_SIZE)
    if rec:
        struct.pack_into("<I", out, 14 * 4, min(2 * _int(rec.get("calls", 0)), 0xFFFFFFFF))
        struct.pack_into("<I", out, 16 * 4, _int(rec.get("kills", 0)))
        struct.pack_into("<II", out, 19 * 4, _int(rec.get("calls", 0)), _int(rec.get("score", 0)))
    return bytes(out)


def _int(v, top: int = 0xFFFFFFFF) -> int:
    try:
        return max(0, min(int(v), top))
    except (TypeError, ValueError):
        return 0


def merge(st: dict, match: dict | None) -> list:
    """Add a match's numbers to the account's records (st["weapon_rec"]).
    Returns the guns that changed."""
    if not match:
        return []
    recs = st.setdefault("weapon_rec", {})
    changed = []
    for gun, row in match.items():
        try:
            key = str(int(gun))
        except (TypeError, ValueError):
            continue
        if not isinstance(row, dict):
            continue
        rec = recs.setdefault(key, {"hits": [0] * PARTS, "shots": 0, "kills": 0, "deaths": 0,
                                    "assists": 0, "headshots": 0, "dist": 0.0, "dist_n": 0, "seconds": 0})
        hits = row.get("hits") or []
        rec["hits"] = [_int(rec["hits"][i] if i < len(rec.get("hits", [])) else 0)
                       + _int(hits[i] if i < len(hits) else 0, 100000) for i in range(PARTS)]
        for k in ("shots", "kills", "deaths", "assists", "headshots", "dist_n", "seconds"):
            rec[k] = _int(rec.get(k, 0)) + _int(row.get(k, 0), 1000000)
        try:
            rec["dist"] = float(rec.get("dist", 0.0)) + max(0.0, min(float(row.get("dist", 0.0)), 1e9))
        except (TypeError, ValueError):
            pass
        if any(k in row for k in AIMED_FIELDS):     # aim_records: the aimed subset (records without it stay as they were)
            had, new = rec.get("aimed_hits") or [], row.get("aimed_hits") or []
            rec["aimed_hits"] = [_int(had[i] if i < len(had) else 0) + _int(new[i] if i < len(new) else 0, 100000)
                                 for i in range(PARTS)]
            for k in ("aimed_shots", "adist_n"):
                rec[k] = _int(rec.get(k, 0)) + _int(row.get(k, 0), 1000000)
            try:
                rec["adist"] = float(rec.get("adist", 0.0)) + max(0.0, min(float(row.get("adist", 0.0)), 1e9))
            except (TypeError, ValueError):
                pass
        changed.append(int(key))
    return sorted(changed)


def block(rec: dict | None) -> bytes:
    """The item record's 96-byte stats block for a gun's record."""
    if not rec:
        return bytes(BLOCK_SIZE)
    hits = [_int(h) for h in (rec.get("hits") or [])][:PARTS]
    hits += [0] * (PARTS - len(hits))
    aimed = [_int(h) for h in (rec.get("aimed_hits") or [])][:PARTS]
    aimed = [min(a, h) for a, h in zip(aimed + [0] * (PARTS - len(aimed)), hits)]     # a subset of the hits
    shots = _int(rec.get("shots", 0))
    aimed_shots = min(_int(rec.get("aimed_shots", 0)), shots)
    n = _int(rec.get("dist_n", 0))
    an = min(_int(rec.get("adist_n", 0)), n)
    try:
        dist = max(0.0, float(rec.get("dist", 0.0)))
        adist = max(0.0, min(float(rec.get("adist", 0.0)), dist)) if an else 0.0
    except (TypeError, ValueError):
        dist = adist = 0.0
    hip = (dist - adist) / (n - an) if n > an else 0.0      # word 21: hip fire's (with nothing aimed: every hit's)
    aim = adist / an if an else 0.0
    out = struct.pack("<7I", *hits) + struct.pack("<7I", *aimed)
    out += struct.pack("<II", shots, aimed_shots)
    out += struct.pack("<III", _int(rec.get("kills", 0)), _int(rec.get("deaths", 0)), _int(rec.get("assists", 0)))
    out += struct.pack("<II", 0, 0)
    out += struct.pack("<ff", hip, aim)
    out += struct.pack("<I", _int(rec.get("seconds", 0)))
    assert len(out) == BLOCK_SIZE
    return out
