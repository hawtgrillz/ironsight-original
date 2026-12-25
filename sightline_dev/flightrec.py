# SPDX-License-Identifier: AGPL-3.0-only
"""The flight recorder behind "!bug" (Dec 22, the owner).

The server log already has every message of every player, but it is one long file for everybody and a report only said
where the player was when they typed it; typed after the match, not even that. This keeps, per player and in memory
only, the last few minutes of what THAT player did and what the server answered, in short entries, so a report can
tell the story by itself: joined, rounds, spawned here, went there, this gun, so many shots and hits, killed, died,
picked up, planted, called a drone, what the server refused, errors, ping, loss, silences.

Three rules:
- Cheap and bounded: at most RING entries per player, PLAYERS players; a movement packet costs a few comparisons and
  gives one position every POS_EVERY seconds. Every hook is wrapped (_safe): a fault here is counted, never raised.
- Only while match_settings "bug_command" is on (off by default). Off, every hook returns at once.
- Only the player's own doings. Entries never hold a name, an account, an address or a word anybody typed: others are
  "a bot" / "an enemy" / "a teammate", chat is not looked at, a command is kept only as one of KNOWN_COMMANDS and
  without what followed it. clean_record() checks this again on the way out, by a list of what may pass.

A match may run in another process than the lobby (workers.py), and the chat always comes in on the lobby's link: the
worker sends the player's record over when their match ends or they leave it, and on request (login_flow:
_flight_ship / _flight_fetch); install() puts it beside the lobby's own.

The state lives in matchstate, so it survives a hot reload; _rec() fills in whatever a record from before an update
doesn't have yet.
"""
from __future__ import annotations

from collections import deque
import functools
import json
import math
import os
import re
import struct
import time

from . import matchstate

RING = 400               # entries of the match kept per player
LOBBY_RING = 60          # and of what they did in the lobby
PLAYERS = 96             # players kept; the longest silent go first
FORGET_SECONDS = 45 * 60.0     # and whoever wasn't heard from for this long, when somebody new comes
KEEP_SECONDS = 330.0     # what a report takes: the last ~5 minutes of the match
POS_EVERY = 2.0          # s between two position samples
FIRE_WINDOW = 5.0        # s of shots and hits counted into one entry
NET_EVERY = 30.0         # s between two ping / loss entries, unless they jump
MERGE_SECONDS = 3.0      # the same thing again within this is one entry with a count
STILL_CM = 60.0          # less than this between two samples: standing still
SHORT_SECONDS = 90.0     # the public timeline: the last so many seconds
SHORT_LINES = 120
AFTER_MATCH_MAX = 20 * 60.0    # a match over longer ago than this isn't what a report is about
LIVE_SECONDS = 20.0      # heard from in a match this recently: still in it
RECORD_BYTES = 120 * 1024      # a record on its way to the main server (the region API takes 256 KB)
VERSION = 1

STATE: dict = matchstate.__dict__.setdefault("FLIGHT_RECORDER", {})
for _k, _f in {"recs": dict, "launch": dict, "errors": lambda: deque(maxlen=40), "faults": dict,
               "on": lambda: [0.0, False]}.items():
    if _k not in STATE:                 # also a part that an update added
        STATE[_k] = _f()

# login_flow fills these in (this module imports neither it nor bots when it loads)
SETTINGS = None          # () -> match settings
INFO = None              # launch id -> {"map", "map_id", "mode"} of the match they are in
WORLD = None             # entity -> {"round", "zone", "carrier"}
LOADOUT = None           # entity -> {"lo", "guns": {slot: gun id}, "drones": [item ids]}
ITEM_OF = None           # item uid -> item index
GUN = None               # (entity, weapon slot) -> the gun they have there now (picked up ones too)
SHIP = None              # (worker) (account, launch id): send this player's record to the lobby's process

FIELDS = {
    "ring": lambda: deque(maxlen=RING), "lobby": lambda: deque(maxlen=LOBBY_RING), "match": dict, "win": dict,
    "ent": lambda: None, "spawned": lambda: None, "next_pos": lambda: 0.0, "pos": lambda: None, "hp": lambda: None,
    "loadout": dict, "slot": lambda: None, "ping": lambda: None, "loss": lambda: None, "net_t": lambda: 0.0,
    "round": lambda: None, "zone": lambda: False, "away": lambda: None, "away_t": lambda: 0.0,
    "touched": lambda: 0.0,
}


def on(now: float | None = None) -> bool:
    """match_settings "bug_command", read at most every 2 s."""
    now = time.monotonic() if now is None else now
    cached = STATE["on"]
    if not 0.0 <= now - cached[0] < 2.0 and SETTINGS is not None:       # (None: login_flow is just being reloaded)
        try:
            cached[1] = SETTINGS().get("bug_command", False) is True
        except Exception:
            cached[1] = False
        cached[0] = now
    return cached[1]


def _safe(fn):
    """A hook: nothing while the setting is off, and a fault in it never reaches the game."""
    @functools.wraps(fn)
    def call(*args, **kwargs):
        try:
            if on():
                return fn(*args, **kwargs)
        except Exception as exc:
            try:
                key = f"{fn.__name__} {type(exc).__name__}"
                if key in STATE["faults"] or len(STATE["faults"]) < 50:
                    STATE["faults"][key] = STATE["faults"].get(key, 0) + 1
            except Exception:
                pass
        return None
    return call


def _rec(aid, launch=None) -> dict:
    aid = int(aid)
    recs = STATE["recs"]
    rec = recs.get(aid)
    if rec is None:
        idle = time.monotonic() - FORGET_SECONDS
        for old in [a for a, r in list(recs.items()) if r.get("touched", 0.0) < idle]:
            recs.pop(old, None)
        if len(recs) >= PLAYERS:
            for old in sorted(list(recs), key=lambda a: (recs.get(a) or {}).get("touched", 0.0))[:PLAYERS // 4]:
                recs.pop(old, None)
        rec = recs.setdefault(aid, {})
    if len(rec) < len(FIELDS):
        for k, f in FIELDS.items():
            if k not in rec:
                rec[k] = f()
    rec["touched"] = time.monotonic()
    if launch is not None:
        STATE["launch"][launch] = aid
        if len(STATE["launch"]) > PLAYERS * 4:
            for k in list(STATE["launch"])[:PLAYERS]:
                STATE["launch"].pop(k, None)
    return rec


def _add(rec: dict, kind: str, _ring: str = "ring", **f) -> list:
    """One entry [time, kind, fields]; the same again right after the last one only counts it up."""
    now, ring = time.time(), rec[_ring]
    last = ring[-1] if ring else None
    if last is not None and last[1] == kind and now - last[0] < MERGE_SECONDS + (last[2].get("n") or 1) * 0.2 \
            and {k: v for k, v in last[2].items() if k != "n"} == f:
        last[2]["n"] = (last[2].get("n") or 1) + 1
        return last
    entry = [round(now, 2), kind, f]
    ring.append(entry)
    return entry


def _in_match(rec: dict) -> bool:
    m = rec["match"]
    return bool(m) and not m.get("end")


def _player_with(entity):
    for p in list(matchstate.MATCH.players.values()):
        if p.entity == entity:
            return p
    return None


# ---------------------------------------------------------------------------
# The match: in, rounds, spawns, positions, out

@_safe
def joined(aid, launch) -> None:
    """The player's EnterGame: a new match for the record (the entries before stay until they are pushed out)."""
    rec = _rec(aid, launch)
    _flush(rec)
    info = _info(launch)
    rec.update(match=dict(info, t0=round(time.time(), 2)), ent=None, spawned=None, round=None, zone=False, slot=None,
               pos=None, hp=None, next_pos=0.0, loadout={})
    _add(rec, "join", map=info.get("map"), mode=info.get("mode"))


def _info(launch) -> dict:
    try:
        return dict(INFO(launch) or {}) if INFO is not None else {}
    except Exception:
        return {}


@_safe
def round_started(aid, launch) -> None:
    rec = _rec(aid, launch)
    if not _in_match(rec):
        rec["match"] = {"t0": round(time.time(), 2)}
    rec["match"].update(_info(launch), live=round(time.time(), 2))
    _add(rec, "live", map=rec["match"].get("map"), mode=rec["match"].get("mode"))


@_safe
def moved(player, pos, p: dict) -> None:
    """A movement packet with a position. Almost always over after the first comparison."""
    now = time.monotonic()
    rec = STATE["recs"].get(player.account_id)
    if not p or (rec is not None and now < rec.get("next_pos", 0.0) and rec.get("ent") == player.entity
            and rec.get("spawned") == p.get("spawned_at")):
        return
    rec = _rec(player.account_id, player.launch_id)
    if not rec["match"].get("mode") and not rec["match"].get("end"):
        # an update in the middle of a match: the record starts here
        rec["match"] = dict(_info(player.launch_id), t0=rec["match"].get("t0") or round(time.time(), 2))
    rec["next_pos"] = now + POS_EVERY
    at = [int(round(float(v))) for v in pos[:3]]
    hp = p.get("hp")
    hp = None if hp is None else int(round(float(hp)))
    rec["match"]["last"] = round(time.time(), 2)
    if rec["spawned"] != p.get("spawned_at") or rec["ent"] != player.entity:
        new_life = rec["spawned"] != p.get("spawned_at")
        rec["spawned"], rec["ent"] = p.get("spawned_at"), player.entity
        _loadout(rec, player.entity)
        _flush(rec)
        if new_life or rec["pos"] is None:
            _add(rec, "spawn", at=at, hp=hp, lo=rec["loadout"].get("lo"), gun=_gun_at(rec, 0), e=player.entity)
        else:
            _add(rec, "class", lo=rec["loadout"].get("lo"), gun=_gun_at(rec, 0), e=player.entity)
        rec["pos"], rec["hp"], rec["slot"] = at, hp, 0
        return
    _world(rec, player.entity)
    if rec["win"] and now - rec["win"].get("t", now) >= FIRE_WINDOW:
        _flush(rec)
    last = rec["ring"][-1] if rec["ring"] else None
    if rec["pos"] is not None and math.dist(at, rec["pos"]) < STILL_CM and hp == rec["hp"]:
        if last is not None and last[1] == "pos":
            last[2]["still"] = round(time.time() - last[0])
            return
        if rec["win"]:
            return
    changed = hp if hp != rec["hp"] else None
    rec["pos"], rec["hp"] = at, hp
    rec["ring"].append([round(time.time(), 2), "pos", {"at": at, "hp": changed} if changed is not None else {"at": at}])


def _world(rec: dict, entity) -> None:
    w = (WORLD(entity) if WORLD is not None else None) or {}
    rnd = w.get("round") or None
    if rnd is not None and rnd != rec["round"]:
        rec["round"] = rnd
        _add(rec, "round", r=int(rnd))
    if bool(w.get("zone")) != bool(rec["zone"]):
        rec["zone"] = bool(w.get("zone"))
        _add(rec, "zone", on=rec["zone"])


def _loadout(rec: dict, entity) -> None:
    try:
        lo = LOADOUT(entity) if LOADOUT is not None else None
    except Exception:
        lo = None
    if lo:
        rec["loadout"] = lo


def _gun_at(rec: dict, slot):
    try:
        gun = GUN(rec["ent"], slot) if GUN is not None and rec["ent"] is not None else None
    except Exception:
        gun = None
    guns = rec["loadout"].get("guns") or {}
    return guns.get(slot, guns.get(str(slot))) if gun is None else int(gun)


@_safe
def finished(player) -> None:
    """The match is over for them (its results went out)."""
    _over(player, "end")


@_safe
def left(player) -> None:
    """Out of the match: after its end, or before it (Exit, a lost connection, a kick)."""
    _over(player, "left")


def _over(player, how: str) -> None:
    rec = STATE["recs"].get(player.account_id)
    if rec is None:
        return
    rec = _rec(player.account_id)
    if rec["match"] and not rec["match"].get("end"):
        _flush(rec)
        rec["match"].update(end=round(time.time(), 2), how=how)
        _add(rec, how)
    if SHIP is not None:
        SHIP(player.account_id, player.launch_id)


# ---------------------------------------------------------------------------
# What their game sent (both lanes; the movement 84 never comes here)

def _flush(rec: dict) -> None:
    """The shots and hits counted since the last time, as one entry."""
    win = rec["win"]
    if not win:
        return
    rec["win"] = {}
    if win.get("shots") or win.get("hits"):
        rec["ring"].append([win.get("at") or round(time.time(), 2), "fire",
                            {"shots": win.get("shots", 0), "hits": dict(win.get("hits") or {}), "gun": win.get("gun")}])


def _window(rec: dict) -> dict:
    win = rec["win"]
    if not win or time.monotonic() - win.get("t", 0.0) >= FIRE_WINDOW:
        _flush(rec)
        win = rec["win"] = {"t": time.monotonic(), "at": round(time.time(), 2), "shots": 0, "hits": {},
                            "gun": _gun_at(rec, rec["slot"] or 0)}
    return win


# lobby requests, by what the player did; "" = nothing to tell
_LOBBY = {0x41: "quick", 0x30: "room_new", 0x31: "room_in", 0x32: "room_out", 0x50: "room_start", 0x39: "room_set",
          0x73: "room_ask", 0x42: "vote", 0x7A: "report_player", 0xE2: "party", 0xE3: "party", 0xE6: "party",
          0xE9: "party", 0xEE: "party", 0x6A: "clan", 0x52: "lobby"}
_SLOT_KINDS = {0: "primary", 1: "secondary", 2: "grenade", 3: "tactical", 4: "melee"}
_TRIGGER = re.compile(rb"^[A-Za-z0-9_ .\-]{1,48}$")


@_safe
def client(session, payload: bytes) -> None:
    """A message from the player's game, before the server answers it."""
    if not payload:
        return
    op = payload[0]
    if op in _SKIP:
        return
    aid = getattr(session, "account_id", None)
    if not aid:
        return
    rec = _rec(aid, getattr(session, "launch_id", None))
    n = len(payload)
    if op == 0xF1:
        if n >= 5 and (rec["ent"] is None or struct.unpack_from("<I", payload, 1)[0] == rec["ent"]):
            _window(rec)["shots"] += 1
    elif op == 0x85:
        slot = payload[1] if n >= 2 else None
        if slot is not None and slot != rec["slot"]:
            rec["slot"] = slot
            _flush(rec)
            _add(rec, "weapon", slot=slot, gun=_gun_at(rec, slot))
    elif op == 0x9C:
        if n >= 3 and payload[1] == 2:
            _add(rec, "reload", gun=_gun_at(rec, payload[2]))
        elif n >= 3 and payload[1] == 1:
            _add(rec, "reload1", gun=_gun_at(rec, payload[2]))
    elif op == 0x92 and n >= 3 and payload[2] < 10:
        _add(rec, "pick_class", "ring" if _in_match(rec) else "lobby", lo=int(payload[2]))
    elif op == 0x98 and n >= 2:
        name = bytes(payload[2:2 + payload[1]])
        if _TRIGGER.match(name):
            _add(rec, "trigger", name=name.decode("ascii"))
    elif op == 0xB3 and n >= 5:
        _add(rec, "pickup", obj=struct.unpack_from("<I", payload, 1)[0], ok=False)
    elif op == 0xDF:
        _add(rec, "drop")
    elif op == 0x9B and n >= 8:
        _add(rec, "throw", gun=struct.unpack_from("<H", payload, 6)[0])
    elif op == 0xD3 and n >= 2:
        drones = rec["loadout"].get("drones") or []
        _add(rec, "drone_hand", slot=int(payload[1]), item=drones[payload[1]] if payload[1] < len(drones) else None)
    elif op in (0xA2, 0xA1):
        _add(rec, "drone_call")
    elif op == 0x9E:
        _add(rec, "drone_drive")
    elif op == 0x8D:
        _add(rec, "respawn_ask")
    elif op == 0x83:
        _add(rec, "leave_ask")
    elif op == 0x58 and n >= 2:
        if n >= 6 and payload[1] == 0:
            _add(rec, "buy", "lobby", goods=struct.unpack_from("<I", payload, 2)[0])
        elif payload[1] == 0x0B:
            _add(rec, "daily", "lobby")
    elif op == 0x5D and n >= 7:
        _add(rec, "buy", "lobby", goods=struct.unpack_from("<I", payload, 1)[0], lo=int(payload[5]))
    elif op == 0x55 and n >= 12 and payload[1] < 10:
        item = ITEM_OF(struct.unpack_from("<Q", payload, 2)[0]) if ITEM_OF is not None else None
        _add(rec, "equip", "ring" if _in_match(rec) else "lobby", item=item, lo=int(payload[10]), slot=int(payload[11]))
    elif op == 0xB7:
        _add(rec, "storage", "lobby")
    elif op == 0x19 and n >= 2 and payload[1] == 0x0C:
        _add(rec, "box", "lobby")
    elif op in _LOBBY:
        _add(rec, _LOBBY[op], "lobby")


# never looked at: movement, chat (2b), friends and whispers (2c, 65, 5f, 60, 6b, 74, 02 42), coupon codes (70)
# nor worth a line: heartbeats, screen openings, hits (counted by what came of them: hit), and the two messages the
# original server never answered either (e0 PlayerAssist, a9 RoomChangeInfo)
_SKIP = frozenset({0x84, 0x2B, 0x2C, 0x65, 0x5F, 0x60, 0x6B, 0x74, 0x02, 0x70, 0x07, 0x6C, 0x90, 0x91, 0xE0, 0xA9})


@_safe
def unanswered(session, payload: bytes) -> None:
    """A message no rule of the server took (and nobody else got): its number only."""
    aid = getattr(session, "account_id", None)
    if aid and payload and payload[0] not in _SKIP:
        rec = _rec(aid)
        _add(rec, "ignored", "ring" if _in_match(rec) else "lobby", op=int(payload[0]))


# what follows "!" in the chat counts only when it is one of these; anything else is chat and is not kept
KNOWN_COMMANDS = frozenset(
    "help commands rank top tutorial level boost boosts chips link unlink reportplayer name mute unmute "
    "strikes gift coupon drones drone lag path mark route cam endbarrel mode map bridge bots respawn pugrules pause "
    "unpause watch robots waves item pass emotes emote kill die drop points net".split())


@_safe
def command(session, word: str) -> None:
    """A chat command, by its first word; what followed it (a name, a text) isn't kept."""
    word = str(word).strip().split(None, 1)[0].lstrip("/!").lower() if str(word).strip() else ""
    aid = getattr(session, "account_id", None)
    if aid and word in KNOWN_COMMANDS:
        rec = _rec(aid)
        _add(rec, "command", "ring" if _in_match(rec) else "lobby", word=word)


# ---------------------------------------------------------------------------
# What came of it

@_safe
def hit(launch, outcome: str, prefix: str = "") -> None:
    """(_hitreg_note) What the server made of one of their hits. ("repeat": it had come already, no news.)"""
    aid = STATE["launch"].get(launch)
    if aid is None or outcome == "repeat":
        return
    hits = _window(_rec(aid))["hits"]
    key = ("m " if prefix else "") + str(outcome)
    if key in hits or len(hits) < 12:
        hits[key] = hits.get(key, 0) + 1


def _pickup_result(session, payload: bytes, msgs) -> None:
    rec = _rec(session.account_id)
    obj = struct.unpack_from("<I", payload, 1)[0]
    for entry in reversed(list(rec["ring"])[-8:]):
        if entry[1] == "pickup" and entry[2].get("obj") == obj:
            entry[2]["ok"] = True
            for m in msgs:
                if len(m) >= 13 and m[:1] == b"\x9c":            # a gun with its rounds: 9c <entity> <u64> <gun>
                    entry[2]["gun"] = struct.unpack_from("<H", m, 13)[0] if len(m) >= 15 else None
            return


_pickup_result = _safe(_pickup_result)


def pickup(session, payload: bytes, msgs):
    """The server's answer to a pickup, handed on as it is."""
    if msgs:
        _pickup_result(session, payload, msgs)
    return msgs


def _side(entity, of) -> str:
    """Who that is for the player `of`: "self", "bot", "matebot", "mate", "enemy" (never a name)."""
    from . import bots
    if entity == of:
        return "self"
    me, bot = bots._PLAYERS.get(of) or {}, (bots._STATE.get("bots") or {}).get(entity)
    other = bot if bot is not None else bots._PLAYERS.get(entity)
    mate = (other is not None and not bots._STATE.get("ffa") and me.get("team") is not None
            and other.get("team") == me.get("team"))
    if bot is not None:
        return "matebot" if mate else "bot"
    return "mate" if mate else "enemy" if other is not None else "world"


def _apart(a, b):
    from . import bots
    pos = []
    for e in (a, b):
        r = bots._PLAYERS.get(e) or (bots._STATE.get("bots") or {}).get(e) or {}
        if r.get("pos") is None:
            return None
        pos.append([float(v) for v in r["pos"][:3]])
    return round(math.dist(pos[0], pos[1]) / 100.0)


@_safe
def death(victim, killer, weapon, headshot=False) -> None:
    """(bots.kill_msgs) Somebody died: a line for the real players it was or who did it."""
    dead = _player_with(victim)
    by = _player_with(killer) if killer != victim else None
    if dead is None and by is None:
        return
    apart = _apart(victim, killer) if killer != victim else None
    for p, kind, other in ((by, "kill", victim), (dead, "death", killer)):
        if p is not None:
            rec = _rec(p.account_id, p.launch_id)
            if kind == "death":
                _flush(rec)             # (a kill's own hit is only counted right after this)
            rec["ring"].append([round(time.time(), 2), kind,
                                {"who": _side(other, p.entity), "gun": int(weapon), "head": bool(headshot),
                                 "m": apart, "at": rec["pos"]}])


@_safe
def net(aid, launch, ping, report) -> None:
    """(pingtime, once a second) Their ping, and what of their traffic got lost."""
    rec = _rec(aid, launch)
    lost, got = (int(report[0]), int(report[1])) if report else (0, 0)
    loss = round(100.0 * lost / (lost + got), 1) if lost + got > 0 else 0.0
    now, before = time.monotonic(), (rec["ping"] or 0, rec["loss"] or 0.0)
    rec["ping"], rec["loss"] = int(ping), loss
    since = now - rec["net_t"]
    if since >= NET_EVERY or (since >= 5.0 and (abs(ping - before[0]) >= 80 or (loss >= 5.0 and before[1] < 5.0))):
        rec["net_t"] = now
        rec["ring"].append([round(time.time(), 2), "net", {"ping": int(ping), "loss": loss}])


# events the server logs anyway (login_flow._log_event) that are about one player: the entry's kind and the numbers
# kept with it. Nothing else of the event is kept.
EVENTS = {
    "udp_silent": ("silent", ("seconds",)), "udp_gap": ("silent", ("seconds", "missed")), "udp_never": ("never", ()),
    "afk_kick": ("afk", ()), "purchase_refused": ("no_buy", ("goods",)), "coupon_refused": ("no_coupon", ()),
    "pickup_with_thrown_refused": ("no_pickup", ()), "room_start_refused": ("no_start", ()), "match_full": ("full", ()),
    "other_mode_wait": ("wait", ()), "private_match_wait": ("wait", ()), "slot_wait_gave_up": ("no_slot", ()),
    "gear_gender_denied": ("no_gear", ()), "entity_mismatch": ("mismatch", ()), "foreign_states": ("mismatch", ()),
    "snd_join_dead": ("sat_out", ()), "knocked": ("knocked", ()), "revived": ("revived", ()),
    "self_revived": ("revived", ()), "fall_damage": ("fall", ("height", "damage")), "respawn_early": ("early", ("since",)),
    "drone_d1_again": ("drone_again", ()), "kamikaze_boom": ("drone_boom", ()), "match_left_lost": ("left_lost", ()),
    "loadout_reset": ("lo_reset", ()), "worker_match": ("sent", ("worker",)),
}
_ROUND_END = re.compile(r"^round (\d+) end\b")
_ENTITY = re.compile(r"0x[0-9a-f]+")
_FLAG = (("ignored", "flag_no"), ("refused", "flag_no"), ("captures", "flag_cap"), ("returns", "flag_back"),
         ("takes", "flag_take"), ("dropped by", "flag_drop"), ("pickup request", ""), ("bomb dropped by", "bomb_drop"))


@_safe
def event(ev: str, fields: dict) -> None:
    """Every line for the server log passes here; the few about one player become an entry."""
    if ev == "server_error":
        where = re.match(r"[a-z_]+", str(fields.get("where") or "").lower())
        STATE["errors"].append([round(time.time(), 2), "error", {
            "where": where.group(0)[:30] if where else "somewhere",
            "kind": re.sub(r"[^A-Za-z]", "", str(fields.get("kind") or ""))[:30],
            "code": re.sub(r"[^A-Za-z0-9_.:]", "", os.path.basename(str(fields.get("at") or "")))[:40]}])
        return
    if ev in ("snd", "ctf_note"):
        _mode_note(str(fields.get("what") or ""), ev)
        return
    known = EVENTS.get(ev)
    if known is None:
        return
    aid = fields.get("account")
    if not aid:
        p = _player_with(fields.get("entity")) if fields.get("entity") else None
        if p is None:
            return
        aid = p.account_id
    rec = _rec(aid)
    kind, keep = known
    _add(rec, kind, "ring" if _in_match(rec) else "lobby",
         **{k: fields[k] for k in keep if isinstance(fields.get(k), (int, float))})


def _mode_note(what: str, ev: str) -> None:
    m = _ROUND_END.match(what)
    if m:
        for p in list(matchstate.MATCH.players.values()):
            rec = STATE["recs"].get(p.account_id)
            if rec is not None and _in_match(_rec(p.account_id)):
                _add(rec, "round_end", r=int(m.group(1)))
        return
    kind = next((k for word, k in _FLAG if word in what), None) if ev == "ctf_note" else \
        "bomb_drop" if what.startswith("bomb dropped by") else "bomb_got" if re.match(r"bomb 0x[0-9a-f]+ to 0x", what) else None
    if not kind:
        return
    for hexed in _ENTITY.findall(what):
        p = _player_with(int(hexed, 16))
        if p is not None:
            _add(_rec(p.account_id), kind)
            return


# ---------------------------------------------------------------------------
# The record for a report

def _copy(ring) -> list:
    for _ in range(5):
        try:
            return [[e[0], e[1], dict(e[2])] for e in list(ring)]
        except RuntimeError:              # another thread added one meanwhile
            continue
    return []


def snapshot(aid) -> dict | None:
    """What is known of this player, as plain JSON, or None. Never raises."""
    try:
        rec = STATE["recs"].get(int(aid))
        if rec is None:
            return None
        touched = rec.get("touched", 0.0)
        rec = _rec(aid)
        rec["touched"] = touched
        _flush(rec)
        now = time.time()
        ring = _copy(rec["ring"])
        match = dict(rec["match"])
        end = float(match.get("end") or (ring[-1][0] if ring else now))
        ring = [e for e in ring if e[0] >= end - KEEP_SECONDS]
        out = {"v": VERSION, "at": round(now, 2), "match": match, "ring": ring, "lobby": _copy(rec["lobby"]),
               "errors": [e for e in _copy(STATE["errors"]) if ring and ring[0][0] <= e[0] <= end + 30],
               "loadout": {"lo": rec["loadout"].get("lo"),
                           "guns": {str(k): v for k, v in (rec["loadout"].get("guns") or {}).items()},
                           "drones": list(rec["loadout"].get("drones") or [])},
               "pos": rec["pos"], "ping": rec["ping"], "loss": rec["loss"]}
        if rec.get("away") and rec.get("away_t", 0.0) > _when(out):
            out = dict(json.loads(rec["away"]), lobby=out["lobby"], at=out["at"])
        return out
    except Exception as exc:
        try:
            STATE["faults"]["snapshot " + type(exc).__name__] = STATE["faults"].get("snapshot " + type(exc).__name__, 0) + 1
        except Exception:
            pass
        return None


def _when(record: dict) -> float:
    """The last sign of a match in it."""
    m, ring = record.get("match") or {}, record.get("ring") or []
    return max(float(m.get("end") or 0.0), float(m.get("last") or 0.0), float(m.get("t0") or 0.0),
               float(ring[-1][0]) if ring else 0.0)


def install(aid, record) -> None:
    """(the lobby's process) A record that a match worker sent: used instead of this process's own when it is newer."""
    try:
        record = clean_record(record)
        if record is not None:
            _rec(aid).update(away=json.dumps(record, separators=(",", ":")), away_t=_when(record))    # small, as text
    except Exception:
        pass


# What may be in a record that leaves this server, entry kind by entry kind. Everything else is dropped, so a field
# added in a hurry (or a record from a server with other code) can't carry anything private into a public post.
_NUM = (int, float)
KINDS = {
    "join": ("map", "mode"), "live": ("map", "mode"), "spawn": ("at", "hp", "lo", "gun", "e"), "class": ("lo", "gun", "e"),
    "pos": ("at", "hp", "still"), "round": ("r",), "round_end": ("r",), "zone": ("on",), "end": (), "left": (),
    "fire": ("shots", "hits", "gun"), "weapon": ("slot", "gun"), "reload": ("gun",), "reload1": ("gun",),
    "pick_class": ("lo",), "trigger": ("name",), "pickup": ("obj", "ok", "gun"), "drop": (), "throw": ("gun",),
    "drone_hand": ("slot", "item"), "drone_call": (), "drone_drive": (), "respawn_ask": (), "leave_ask": (),
    "buy": ("goods", "lo"), "daily": (), "equip": ("item", "lo", "slot"), "storage": (), "box": (), "ignored": ("op",),
    "command": ("word",), "kill": ("who", "gun", "head", "m", "at"), "death": ("who", "gun", "head", "m", "at"),
    "net": ("ping", "loss"), "error": ("where", "kind", "code"), "flag_no": (), "flag_cap": (), "flag_back": (),
    "flag_take": (), "flag_drop": (), "bomb_drop": (), "bomb_got": (),
    **{k: () for k in _LOBBY.values()}, **{k: f for k, f in EVENTS.values()},
}
KINDS["silent"] = ("seconds", "missed")
_WORD = re.compile(r"^[A-Za-z0-9_ .:\-]{0,48}$")
_DOTTED = re.compile(r"\d+\.\d+\.\d+\.\d+|[0-9a-fA-F]{0,4}(?::[0-9a-fA-F]{0,4}){3,}")


def _value(v, deep: bool = True):
    """A number, a short plain word, or a small list / table of them; else None."""
    if v is None or isinstance(v, bool):
        return v
    if isinstance(v, _NUM):
        return v if math.isfinite(v) else None
    if isinstance(v, str):
        return v if _WORD.match(v) and not _DOTTED.search(v) else None
    if deep and isinstance(v, (list, tuple)):
        return [_value(x, False) for x in v[:16]]
    if deep and isinstance(v, dict):
        return {str(k)[:24]: _value(x, False) for k, x in list(v.items())[:16] if _WORD.match(str(k))}
    return None


def _entries(rows, most: int) -> list:
    out = []
    for e in (rows if isinstance(rows, (list, tuple)) else [])[-most:]:
        if not (isinstance(e, (list, tuple)) and len(e) == 3 and isinstance(e[0], _NUM) and isinstance(e[2], dict)):
            continue
        may = KINDS.get(e[1]) if isinstance(e[1], str) else None
        if may is None or (e[1] == "command" and e[2].get("word") not in KNOWN_COMMANDS):
            continue
        out.append([e[0], e[1], {k: _value(v) for k, v in e[2].items() if k in may or k == "n"}])
    return out


def clean_record(record) -> dict | None:
    """A record with only what KINDS allows in it, not bigger than RECORD_BYTES; None if it isn't one."""
    if not isinstance(record, dict):
        return None
    m = record.get("match") if isinstance(record.get("match"), dict) else {}
    lo = record.get("loadout") if isinstance(record.get("loadout"), dict) else {}
    out = {"v": _value(record.get("v")), "at": _value(record.get("at")),
           "match": {k: _value(m.get(k)) for k in ("map", "map_id", "mode", "t0", "live", "last", "end", "how", "worker")
                     if m.get(k) is not None},
           "ring": _entries(record.get("ring"), RING), "lobby": _entries(record.get("lobby"), LOBBY_RING),
           "errors": _entries(record.get("errors"), 40),
           "loadout": {k: _value(lo.get(k)) for k in ("lo", "guns", "drones")},
           "pos": _value(record.get("pos")), "ping": _value(record.get("ping")), "loss": _value(record.get("loss"))}
    while len(json.dumps(out)) > RECORD_BYTES and out["ring"]:
        out["ring"] = out["ring"][len(out["ring"]) // 4 + 1:]
    return out


def in_match_now(record) -> bool:
    m = (record or {}).get("match") or {}
    return bool(m) and not m.get("end") and float(record.get("at") or 0.0) - _when(record) < LIVE_SECONDS


def since_match(record) -> float | None:
    """Seconds between the end of their last match and the report; None without one in the last AFTER_MATCH_MAX."""
    if not record or not record.get("match") or in_match_now(record):
        return None
    gone = float(record.get("at") or 0.0) - _when(record)
    return max(0.0, gone) if gone <= AFTER_MATCH_MAX else None


# ---------------------------------------------------------------------------
# In words

_NAMES: dict = {}


def _names() -> dict:
    """{"guns": {id: name}, "items": {id: name}, "goods": {id: name}, "modes": {id: name}, "ops": {id: name}}"""
    if _NAMES:
        return _NAMES
    guns, items, goods, modes, ops = {}, {}, {}, {}, {}
    try:
        from . import bots
        guns.update({int(k): _pretty(str(v["name"])) for k, v in bots.GUNS.items() if v.get("name")})
    except Exception:
        pass
    try:
        from . import progress
        data = progress.data()
        for k, w in (data.get("weapons") or {}).items():
            if w.get("name"):
                guns[int(k)] = str(w["name"])
                goods.update({int(g): str(w["name"]) for g in [w.get("goods"), *(w.get("buy_goods") or ())] if g})
        for k, g in (data.get("goods") or {}).items():
            if g.get("name"):
                goods[int(k)] = str(g["name"])
                if g.get("item") is not None:
                    items.setdefault(int(g["item"]), str(g["name"]))
    except Exception:
        pass
    here = os.path.dirname(os.path.abspath(__file__))
    for table, name, pick in ((modes, "mode_rules.json", lambda v: v.get("name") if isinstance(v, dict) else None),
                              (ops, "opnames.json", lambda v: v)):
        try:
            with open(os.path.join(here, name), encoding="utf-8") as fh:
                table.update({int(k): str(pick(v)) for k, v in json.load(fh).items() if str(k).isdigit() and pick(v)})
        except (OSError, ValueError, AttributeError):
            pass
    _NAMES.update(guns=guns, items=items, goods=goods, modes=modes, ops=ops)
    return _NAMES


def _pretty(name: str) -> str:
    return name.replace("_", " ").title() if name.isupper() and len(name) > 6 else name.replace("_", " ")


def gun_name(gun) -> str:
    if gun is None:
        return ""
    if int(gun) == 0xFFFF:
        return "a barrel"
    return _names()["guns"].get(int(gun)) or f"weapon {int(gun)}"


def mode_name(mode) -> str:
    try:
        return _names()["modes"].get(int(mode)) or f"mode {int(mode)}"
    except (TypeError, ValueError):
        return "?"


def map_name(name) -> str:
    return str(name or "?").replace("_", " ").title()


_WHO = {"self": "yourself", "bot": "a bot", "matebot": "a bot of your team", "mate": "a teammate", "enemy": "an enemy",
        "world": "the map"}
_HITS = {"damage": "did damage", "target_dead": "target already dead", "protected": "target still spawn protected",
         "friendly": "on a teammate", "match_over": "match already over", "no_target": "nobody the server knows there",
         "drone": "on a drone", "self": "on yourself", "other": "not understood",
         "shooter_dead": "refused, you were already dead", "short": "not readable"}
_TEXT = {
    "end": "the match ended", "left": "left the match", "drop": "dropped the bomb or flag", "drone_call": "called the drone",
    "drone_drive": "got in or out of a drone", "respawn_ask": "asked to respawn", "leave_ask": "pressed Exit",
    "daily": "bought in the Daily Store", "storage": "took something from Storage", "box": "claimed a Funding Box",
    "flag_no": "touched a flag, the server said no", "flag_cap": "captured the flag", "flag_back": "returned the flag",
    "flag_take": "took the flag", "flag_drop": "dropped the flag", "bomb_drop": "dropped the bomb",
    "bomb_got": "has the bomb", "quick": "pressed Quick Match", "room_new": "made a custom room",
    "room_in": "went into a room", "room_out": "left the room", "room_start": "pressed Start in the room",
    "room_set": "changed the room", "room_ask": "answered or sent a room invite", "vote": "voted for a map",
    "report_player": "used the report button", "party": "used the party menu", "clan": "used the clan menu",
    "lobby": "back to the lobby", "never": "their movement never reached the server",
    "afk": "taken out for being away", "no_coupon": "a coupon code was refused",
    "no_pickup": "the server left that gun on the ground", "no_start": "the server refused to start the room",
    "full": "the match was full", "wait": "had to wait for the next match", "no_slot": "found no free match",
    "no_gear": "the server refused a piece of gear", "mismatch": "game and server disagreed about which character is theirs",
    "sat_out": "waits for the next round", "knocked": "was knocked down", "revived": "is back up",
    "drone_again": "the drone reported in twice", "drone_boom": "their drone blew up",
    "left_lost": "left early, counted as a loss", "lo_reset": "the server reset a loadout",
}


def _at(v) -> str:
    return " ".join(str(int(x)) for x in v) if isinstance(v, (list, tuple)) and len(v) == 3 and None not in v else "?"


def words(entry, private: bool = False) -> str:
    """One entry as a line of plain English. Names nobody."""
    _t, kind, f = entry
    n = f" (x{f['n']})" if (f.get("n") or 1) > 1 else ""
    gun, lo = gun_name(f.get("gun")), f.get("lo")
    if kind == "join":
        s = f"joined {map_name(f.get('map'))}, {mode_name(f.get('mode'))}"
    elif kind == "live":
        s = "the match started for them"
    elif kind in ("spawn", "class"):
        s = (f"spawned at {_at(f.get('at'))}" if kind == "spawn" else "changed class at the spawn") \
            + (f", loadout {lo + 1}" if isinstance(lo, int) else "") + (f", {gun}" if gun else "") \
            + (f"  [entity {f.get('e')}]" if private and f.get("e") else "")
    elif kind == "pos":
        s = f"at {_at(f.get('at'))}" + (f", HP {f['hp']}" if f.get("hp") is not None else "") \
            + (f", stayed there {f['still']} s" if (f.get("still") or 0) >= 3 else "")
    elif kind in ("round", "round_end"):
        s = f"round {f.get('r')} " + ("began" if kind == "round" else "ended")
    elif kind == "zone":
        s = "stepped into the zone" if f.get("on") else "left the zone"
    elif kind == "fire":
        hits = {k: v for k, v in (f.get("hits") or {}).items() if v}
        s = f"fired {f.get('shots') or 0} shots" + (f" with {gun}" if gun else "")
        s += (", hits: " + ", ".join(f"{v} {'melee, ' if k.startswith('m ') else ''}{_HITS.get(k[2:] if k.startswith('m ') else k, k)}"
                                     for k, v in sorted(hits.items(), key=lambda x: -x[1]))) if hits else ", no hits"
    elif kind == "weapon":
        s = "switched to " + (gun or _SLOT_KINDS.get(f.get("slot")) or f"weapon slot {f.get('slot')}")
    elif kind in ("reload", "reload1"):
        s = ("reloaded" if kind == "reload" else "loaded one round into") + (f" {gun}" if gun else " the gun")
    elif kind == "pick_class":
        s = f"picked loadout {(lo or 0) + 1}"
    elif kind == "trigger":
        name = str(f.get("name") or "")
        s = ("planted the bomb" if name.startswith("check_finish_install_dem_") else
             "defused the bomb" if name.startswith("check_defuse_bomb_") else f"used {name}")
    elif kind == "pickup":
        s = (f"picked up {gun or 'something'}" if f.get("ok") else "tried to pick something up, the server gave nothing") \
            + (f"  [object {f.get('obj')}]" if private else "")
    elif kind == "throw":
        s = f"threw {gun or 'a grenade'}"
    elif kind == "drone_hand":
        s = "took a drone in hand" + (f": {_names()['items'].get(f['item'], '')}" if f.get("item") in _names()["items"] else "")
    elif kind == "buy":
        name = _names()["goods"].get(f.get("goods"))
        s = f"bought {name}" if name else f"bought item {f.get('goods')}"
        s = s.replace("bought", "tried to buy", 1)
    elif kind == "no_buy":
        s = f"the server refused to sell {_names()['goods'].get(f.get('goods')) or f.get('goods')}"
    elif kind == "equip":
        s = f"equipped {_names()['items'].get(f.get('item')) or 'item ' + str(f.get('item') or '?')}" \
            + (f" in loadout {lo + 1}" if isinstance(lo, int) and lo < 10 else "")
    elif kind == "ignored":
        s = f"the server had no answer to a {_names()['ops'].get(f.get('op'), '?')} message ({int(f.get('op') or 0):02x})"
    elif kind == "command":
        s = f"typed !{f.get('word')}"
    elif kind in ("kill", "death"):
        who = _WHO.get(f.get("who"), "someone")
        if kind == "death" and f.get("who") == "self":
            s = "died by their own hand" if f.get("gun") else "died (a fall or the map)"
        else:
            s = (f"killed {who}" if kind == "kill" else f"was killed by {who}") + (f" with {gun}" if gun else "") \
                + (", headshot" if f.get("head") else "") + (f", {f['m']} m away" if f.get("m") is not None else "")
    elif kind == "net":
        s = f"ping {f.get('ping')} ms, loss {f.get('loss')} %"
    elif kind == "silent":
        s = f"nothing from their game for {f.get('seconds')} s" \
            + (f" ({f['missed']} packets lost)" if f.get("missed") else "")
    elif kind == "fall":
        s = f"fell {round((f.get('height') or 0) / 100.0, 1)} m, lost {f.get('damage')} HP"
    elif kind == "early":
        s = f"respawned after only {round(float(f.get('since') or 0), 1)} s"
    elif kind == "sent":
        s = "sent into a match"
    elif kind == "error":
        s = f"the server had an error ({f.get('where')})" + (f"  [{f.get('kind')} {f.get('code')}]" if private else "")
    else:
        s = _TEXT.get(kind, kind)
    return s.replace("yourself", "themselves").replace("your team", "their team").replace("your ", "their ") \
        .replace("you were", "they were") + n


def _joined_rows(record: dict, first: float, last: float) -> list:
    rows = [e for k in ("ring", "errors", "lobby") for e in record.get(k) or [] if first <= e[0] <= last]
    return sorted(rows, key=lambda e: e[0])


def _clock(seconds: float) -> str:
    s = int(round(abs(seconds)))
    return f"{'+' if seconds >= 0.5 else '-'}{s // 60}:{s % 60:02d}"


def timeline(record: dict, short: bool = False, private: bool = False) -> list[str]:
    """The record as lines, oldest first, the time before the report or, for a match already over, before its end.
    short: only the last SHORT_SECONDS of the match (and what came after it)."""
    if not record:
        return []
    at = float(record.get("at") or time.time())
    end = _when(record) if since_match(record) is not None else at
    if short:
        rows = _joined_rows(record, end - SHORT_SECONDS, at)
    else:
        rows = _joined_rows(record, 0.0, at + 60)
    cut = max(0, len(rows) - SHORT_LINES) if short else 0
    out = [f"(... {cut} earlier lines left out)"] if cut else []
    for e in rows[cut:]:
        clock = time.strftime("%H:%M:%S", time.gmtime(e[0])) + "  " if private else ""
        out.append(f"{clock}{_clock(e[0] - end):>6}  {words(e, private)}")
    return out


def last_of(record: dict, *kinds):
    return next((e for e in reversed(record.get("ring") or []) if e[1] in kinds), None)


_QUIET = {"pos", "net", "end", "left", "lobby", "round_end", "command", "leave_ask"}


def _ago(seconds: float) -> str:
    s = max(0, int(round(seconds)))
    return f"{s} s" if s < 100 else f"{round(s / 60)} minutes"


def facts(record: dict | None, server: str = "") -> list[str]:
    """The short part of a report: where, loadout, connection, the last death and action. Public."""
    record = record or {}
    m, at = record.get("match") or {}, float(record.get("at") or 0.0)
    live, gone = in_match_now(record), since_match(record)
    out = []
    if live or gone is not None:
        where = f"{map_name(m.get('map'))}, {mode_name(m.get('mode'))}" + (f", {server}" if server else "")
        t0 = float(m.get("live") or m.get("t0") or 0.0)
        played = _when(record) - t0 if t0 else 0.0
        out.append(f"Match: {where}")
        out.append((f"Reported during the match, {int(played // 60)}:{int(played % 60):02d} in" if live else
                    f"Reported about {_minutes(gone)} after the match"))
    else:
        out.append("Where: in the lobby" + (f", {server}" if server else ""))
        return out
    if record.get("pos"):
        out.append(("Position: " if live else "Last position: ") + _at(record["pos"]))
    lo = record.get("loadout") or {}
    guns = lo.get("guns") or {}
    names = [gun_name(guns[s]) for s in ("0", "1") if guns.get(s)]
    drones = [_names()["items"][d] for d in lo.get("drones") or [] if d in _names()["items"]]
    if names:
        out.append("Loadout" + (f" {lo['lo'] + 1}" if isinstance(lo.get("lo"), int) else "") + ": " + " + ".join(names)
                   + (f"; drones: {', '.join(drones)}" if drones else ""))
    if record.get("ping") is not None:
        out.append(f"Connection: ping {record['ping']} ms, loss {record.get('loss') or 0} %")
    end = at if live else _when(record)
    dead = last_of(record, "death")
    if dead is not None:
        out.append(f"Last death: {_ago(end - dead[0])} before{'' if live else ' the end'}, "
                   + words(dead).replace("was killed by", "by", 1).replace("died by", "by", 1))
    act = next((e for e in sorted(record.get("ring") or [], key=lambda e: e[0], reverse=True) if e[1] not in _QUIET and e[1] != "death"), None)
    if act is not None:
        out.append(f"Last action: {_ago(end - act[0])} before{'' if live else ' the end'}, {words(act)}")
    return out


def _minutes(seconds) -> str:
    n = max(1, int(round(float(seconds or 0) / 60.0)))
    return "a minute" if n == 1 else f"{n} minutes"
