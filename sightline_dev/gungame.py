# SPDX-License-Identifier: AGPL-3.0-only
"""GunGame (game mode 55): every kill moves you toward the next gun.

Traced from the 7 official GunGame replays (Oct 25; the spec with its
evidence is in docs/gungame.md):

- The match uses one of the client's six weapon sets (gamemode_gg.lua,
  gungame_mode_weapons_N / _attaches_N; gungame_sets.json here), told to
  the client once in the opening: ExtGamePacket f9 06 <u32 set>.
- Each player has points p, 0 to 36 (their Kills on the scoreboard); the
  weapon is level p // 2 of the set: two points per gun, 18 guns, 36 wins.
- A kill gives the killer 1 point, 2 when the victim leads the match (most
  points, fewer deaths first) at a higher level than the killer. A knife
  kill also takes 2 points off the victim (not below 0).
- Every kill: UpdateTeamScore 3e with the leader's level; a level-up adds
  AddPlayerWeapon b5 (the new gun, uid 0, its attachment as part 0) and
  f9 03 <entity> <slot> (the game drops its other guns), all before the
  KillPlayer, whose killer / victim kill bytes are the new points.
- Every life starts with the current gun (loadout block: that gun in its
  item slot, the player's own knife, nothing else) and f9 03 after it.

State lives in matchstate so a hot reload in the middle of a match keeps it.
"""
from __future__ import annotations

import json
import os
import random
import struct
import threading

from . import gungame_week, matchstate

MODE = 55
TEAM_MODE = 56          # GunDeathMatch: gamemode_gdm.lua, the same six sets, two teams
POINTS_PER_LEVEL = 2
LEVELS = 18
WIN_POINTS = POINTS_PER_LEVEL * LEVELS          # 36
SHIELD, SHIELD_PISTOL, SHIELD_PISTOL_ITEM = 209, 210, 2017
# melee bases (a kill with one takes a level off the victim)
MELEE = frozenset((197, 204, 208, 214, 215, 218, 238, 240, 241))
SETS_PATH = os.path.join(os.path.dirname(__file__), "gungame_sets.json")

S: dict = matchstate.__dict__.setdefault("GUNGAME_STATE", {
    "active": False, "set": 0, "points": {}, "deaths": {}})
_lock = matchstate.__dict__.setdefault("GUNGAME_LOCK", threading.RLock())
_SETS: list = []


def sets() -> list:
    if not _SETS:
        with open(SETS_PATH, encoding="utf-8") as fh:
            _SETS.extend(json.load(fh)["sets"])
    return _SETS


def start(set_no: int | None = None, rng=random, weekly: bool = False, each_match: bool = False, cyborg=False) -> None:
    """A new GunGame match: a weapon set (0-5), everyone at 0 points.
    weekly: the week's drawn ladder instead (gungame_week),
    shown as list 0, which newer launchers rewrite with the
    same draw at each start (match setting "gungame_weekly").
    each_match (with weekly; match setting "gungame_draw_each_match", the owner's pick, Nov 21): one of
    the week's six draws at random, not the one this server played last,
    shown as its list (newer launchers write all six).
    cyborg (with weekly; match setting "gungame_cyborg_pool"): true = with each_match, the ladder of Cyborg's guns is one of
    those; "only" = always that one; else never (gungame_week.cyborg_list)."""
    n = len(sets())
    with _lock:
        if weekly:
            week = gungame_week.week_of()
            k, pool = 0, gungame_week.load_pool()
            own = gungame_week.cyborg_list(pool)
            if own is not None and cyborg == "only":
                k = own
            elif each_match:
                choices = [i for i in range(gungame_week.LISTS) if i != S.get("last_list") and (i != own or cyborg is True)]
                k = rng.choice(choices)
                S["last_list"] = k
            S.update(active=True, set=k, ladder=gungame_week.draw(pool, week, k), week=week,
                     points={}, deaths={}, skins={})
            return
        S.update(active=True, set=int(set_no) % n if set_no is not None else rng.randrange(n),
                 ladder=None, week=None, points={}, deaths={}, skins={})


def reset() -> None:
    with _lock:
        S.update(active=False, points={}, deaths={}, skins={})


def active() -> bool:
    return bool(S.get("active"))


def points(key) -> int:
    return int(S["points"].get(key, 0))


def level(key) -> int:
    return min(LEVELS - 1, points(key) // POINTS_PER_LEVEL)


def weapon(key) -> dict:
    """The gun of a player's current level ({item, base, slot, mag, reserve,
    att, name})."""
    return (S.get("ladder") or sets()[S["set"]])[level(key)]


def set_msg() -> bytes:
    """ExtGamePacket f9 06 <u32 set>: which of the client's lists the HUD
    shows (handler 0x140318146 stores it unchecked: only 0-5)."""
    return b"\xf9\x06" + struct.pack("<I", int(S["set"]))


def slot_msg(entity: int, key) -> bytes:
    """ExtGamePacket f9 03 <u32 entity> <u8 slot>: the game clears the
    character's weapon slots 0-3 but this one (handler 0x140317fee)."""
    return b"\xf9\x03" + struct.pack("<IB", entity, int(weapon(key)["slot"]))


# Your own skins (Nov 21): with S["own_skins"] (login_flow sets it from match_settings "gungame_own_skins") a
# level's gun that is also in the player's own loadout with a skin (another item of the same gun) comes as that
# item, the level's attachment on it. remember_skins keeps each player's from the loadout blocks GunGame
# rewrites (apply_block), so a level-up's AddPlayerWeapon (give_msgs) has them too.
def remember_skins(key, weapons) -> None:
    if not S.get("own_skins") or key is None:
        return
    mine = {}
    for e in list(weapons or [])[:4]:
        try:
            base, item, uid = (int(v) for v in e[0])
        except (TypeError, ValueError, IndexError):
            continue
        # (an entry of ours has uid 0: a block GunGame already rewrote, sent back, keeps what was remembered)
        if base and item and item != 0xFFFF and uid:
            mine[base] = (base, item, uid)
    if mine:
        with _lock:
            S.setdefault("skins", {}).setdefault(key, {}).update(mine)


# (Nov 25) the loadout the match started with held only some of the ladder's guns: S["skins_hook"](key,
# base) (login_flow: the account's saved equips, every loadout, its active one first) finds a skinned item of that gun
# in any of the player's loadouts; what it finds is remembered with the rest.
def _skin_ref(w: dict, key):
    if not S.get("own_skins") or key is None:
        return None
    base = int(w["base"])
    ref = ((S.get("skins") or {}).get(key) or {}).get(base)
    if ref is None and S.get("skins_hook") is not None:
        try:
            ref = S["skins_hook"](key, base)
        except Exception:                   # noqa: BLE001  (a plain gun rather than no gun)
            ref = None
        if ref is not None:
            with _lock:
                S.setdefault("skins", {}).setdefault(key, {})[base] = tuple(ref)
    if ref is None or int(ref[1]) == int(w["item"]):
        return None
    return ref


def _entry(w: dict, key=None) -> list:
    ref = _skin_ref(w, key) or (int(w["base"]), int(w["item"]), 0)
    if w.get("att"):
        return [ref, 1, [(int(w["att"][0]), int(w["att"][1]), 0)] + [None] * 4]
    return [ref, 0, []]


# The block tail's role string (u8 length + ASCII after its first 33 bytes;
# login_flow.parse_loadout_block). Every official GunGame loadout block had
# "gungame_player" (242 of 242 bd and 22 of 22 own 8d in 26.rep), ours none.
# Without it the game draws slot 0 at a respawn, so on a level whose gun is
# a slot-1 sidearm (M1014, Jackhammer, the pistols) the player came back
# with nothing in hand (Oct 29; their game drew 85 00 each time, the official ones 85 01).
# The role alone wasn't it (Oct 29, a player again on the test server:
# role sent, their game still drew 85 00 on the M1014 and pistol levels). The
# tail's last byte, after the role, is the slot the character spawns holding:
# 1,190 official GunGame respawns (8d / bd) have 0 with the gun in slot 0, 1
# with it in slot 1, 4 on the knife level; ours was always 0.
ROLE = b"gungame_player"
ROLE_AT = 33


def with_role(tail: bytes, role: bytes = ROLE, hold: int | None = None) -> bytes:
    if len(tail) < ROLE_AT + 2:
        return tail
    n = tail[ROLE_AT]
    if len(tail) < ROLE_AT + 1 + n + 1:
        return tail
    rest = tail[ROLE_AT + 1 + n:]
    if hold is not None and rest:
        rest = bytes([int(hold) & 0xFF]) + rest[1:]
    return tail[:ROLE_AT] + bytes([len(role)]) + role + rest


def apply_block(d: dict, key) -> dict:
    """A parsed loadout block with GunGame's weapons: the level's gun in its
    item slot (attachment as part 0, uid 0), the character's own knife in
    slot 4 (the Mace level puts the Mace there), slot 9 as always and the
    shield's handgun in slot 12 on the shield level, and the role
    "gungame_player". No secondary, grenades or tacticals (1,115 official
    respawn blocks)."""
    old = list(d.get("weapons") or [])
    if len(old) < 13:
        return d
    w = weapon(key)
    remember_skins(key, old)
    new = [None] * 13
    new[9] = old[9] or [(0, 0xFFFF, 0), 0, []]
    new[4] = old[4]
    new[int(w["slot"])] = _entry(w, key)
    if int(w["base"]) == SHIELD:
        new[12] = [(SHIELD_PISTOL, SHIELD_PISTOL_ITEM, 0), 0, []]
    d = dict(d)
    d["weapons"] = new
    if isinstance(d.get("tail"), (bytes, bytearray)):
        d["tail"] = with_role(bytes(d["tail"]), hold=int(w["slot"]))
    return d


def give_msgs(entity: int, w: dict, key=None) -> list[bytes]:
    """AddPlayerWeapon b5 <u32 entity> <u8 item slot> <weapon entry> <u16
    magazine> <u16 reserve> for a level's gun (the shield: its handgun in
    slot 12 first), then f9 03."""
    out = []
    if int(w["base"]) == SHIELD:
        out.append(_b5(entity, 12, [(SHIELD_PISTOL, SHIELD_PISTOL_ITEM, 0), 0, []], 7, 21))
    out.append(_b5(entity, int(w["slot"]), _entry(w, key), int(w["mag"]), _reserve(w)))
    out.append(b"\xf9\x03" + struct.pack("<IB", entity, int(w["slot"])))
    return out


# Spare ammo for a level gun the official ladder gave none (Nov 10): its magazine only, then the game switched away from
# the empty gun. Such a gun now comes with EMPTY_RESERVE_MAGS magazines more
# (match_settings "gungame_empty_reserve_mags"; 0 = none, as before).
EMPTY_RESERVE_MAGS = 5
# Rounds more than the ladder's for some level guns (Nov 10): gun base -> extra reserve.
# match_settings "gungame_extra_reserve": {base: rounds} replaces it.
EXTRA_RESERVE = {193: 2}          # M320 GLM: 1 + 1 -> 1 + 3


def _extra_reserve(base: int) -> int:
    try:
        from . import login_flow
        table = login_flow.match_settings().get("gungame_extra_reserve")
        if isinstance(table, dict):
            return max(0, int(table.get(str(base), table.get(base, 0)) or 0))
    except Exception:
        pass
    return EXTRA_RESERVE.get(int(base), 0)


def _reserve(w: dict) -> int:
    reserve, mag = int(w.get("reserve") or 0), int(w.get("mag") or 0)
    extra = _extra_reserve(int(w.get("base") or 0))
    if reserve > 0 or mag <= 0:
        return max(0, min(reserve + extra, 0xFFFF))
    try:
        from . import login_flow
        n = int(login_flow.match_settings().get("gungame_empty_reserve_mags", EMPTY_RESERVE_MAGS))
    except Exception:
        n = EMPTY_RESERVE_MAGS
    return max(0, min(mag * n, 0xFFFF))


def _b5(entity: int, slot: int, entry: list, mag: int, reserve: int) -> bytes:
    ref, has, parts = entry

    def r(x):            # an empty ref is just u16 FFFF, as in a loadout block
        return b"\xff\xff" if x is None else struct.pack("<HHQ", *x)
    body = r(ref) + bytes([has]) + (b"".join(r(p) for p in parts) if has else b"")
    return b"\xb5" + struct.pack("<IB", entity, slot) + body + struct.pack("<HH", mag, reserve)


def _leader():
    """The key ranked first: most points, then fewest deaths."""
    pts, deaths = S["points"], S["deaths"]
    if not pts:
        return None
    return min(pts, key=lambda k: (-pts[k], deaths.get(k, 0)))


REAL_LEAD = "real_lead"


# A kill worth two (Dec 23, a player).
# That is the original's: whoever kills the leader from a lower level gets 2 (304 kills in the two recordings at hand: 34
# gave 2 and 32 of them are this rule; 3 of 16 first kills gave 2, 2 of them this rule). S["leader_bonus"] False (match
# setting "gungame_leader_bonus", login_flow): every kill is 1. "real_lead" (ours): 2 only when the victim leads alone (more points
# than everyone else, no tie broken by deaths) and the killer has a point already, so nobody's first kill is ever worth 2.
def on_kill(killer_key, victim_key, weapon_base: int, world: bool = False, self_loss: int = 0,
            knife_loss: int = POINTS_PER_LEVEL):
    """Score one death. Returns (killer points, victim points, levelled up?)
    or None when it isn't a kill that counts (a world death).

    A suicide or a fall (the player's own death, see
    login_flow.world_death) costs self_loss points. Official: none (both
    Gun Game self-kills in the recordings kept the player's points, 22.rep
    at 29, 73.rep at 24). Nov 10, a player; the owner's pick: a gun,
    2 points, as a knife death.

    knife_loss: the points a melee kill takes off its victim. Official: a gun
    (2); any other death by an enemy takes none."""
    with _lock:
        if world or killer_key is None:
            S["deaths"][victim_key] = S["deaths"].get(victim_key, 0) + 1
            return None
        pk, pv = points(killer_key), points(victim_key)
        if killer_key == victim_key:
            S["deaths"][victim_key] = S["deaths"].get(victim_key, 0) + 1
            new_v = max(0, pv - max(0, int(self_loss or 0))) if pv < WIN_POINTS else pv
            S["points"][victim_key] = new_v
            return new_v, new_v, False
        rule = S.get("leader_bonus", True)
        lead = _leader() if rule else None
        if rule == REAL_LEAD and (not pk or any(p >= pv for k, p in S["points"].items() if k != victim_key)):
            lead = None
        bonus = 2 if (lead == victim_key and pv // POINTS_PER_LEVEL > pk // POINTS_PER_LEVEL) else 1
        new_k = min(WIN_POINTS, pk + bonus)
        new_v = max(0, pv - max(0, int(knife_loss or 0))) if int(weapon_base) in MELEE else pv
        S["points"][killer_key] = new_k
        S["points"][victim_key] = new_v
        S["deaths"][victim_key] = S["deaths"].get(victim_key, 0) + 1
        up = new_k // POINTS_PER_LEVEL > pk // POINTS_PER_LEVEL and new_k < WIN_POINTS
        return new_k, new_v, up


def leader_level() -> int:
    return max(S["points"].values(), default=0) // POINTS_PER_LEVEL


def team_score_msg() -> bytes:
    """UpdateTeamScore 3e on every kill: u16, u16 (unknown; the official
    values changed per match), u32 0, u32 0, u32 the leader's level, 8 x 00."""
    return b"\x3e" + struct.pack("<HHIII", 0x19, 0x26, 0, 0, leader_level()) + bytes(8)


def team_levels(team_of) -> dict:
    """GunDeathMatch (56): each team's best level, {0: NAF, 1: EDEN}, from
    team_of(stat key) -> 0 / 1 / None."""
    out = {0: 0, 1: 0}
    with _lock:
        pts = list(S["points"].items())
    for k, p in pts:                 # (team_of takes the bots' lock: not under ours)
        t = team_of(k)
        if t in out:
            out[t] = max(out[t], min(LEVELS, int(p) // POINTS_PER_LEVEL))
    return out


def gdm_score_msg(levels: dict) -> bytes:
    """UpdateTeamScore 3e for GunDeathMatch: the two teams' best levels
    where Team Deathmatch has its team scores (u32 at 5 and 9), the
    leader's level after them as in GunGame. Built Nov 2 without a
    recording; the five official GunDeathMatch recordings found since
    (2021, a player, Nov 14) agree: their 3e (13 bytes then: u16, u16,
    u32 NAF best level, u32 EDEN best level) ended 18 vs 10-16."""
    return b"\x3e" + struct.pack("<HHIII", 0x19, 0x26, int(levels.get(0, 0)), int(levels.get(1, 0)),
                                  leader_level()) + bytes(8)


def winner():
    with _lock:
        return next((k for k, p in S["points"].items() if p >= WIN_POINTS), None)
