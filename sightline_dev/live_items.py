# SPDX-License-Identifier: AGPL-3.0-only
"""Shotgun Match's items on the map (gamemode_sgtd.lua: lua_call_set_live_drop_item_list(0, 1); Snowball's
gamemode_ctb.lua has the same line). Match setting "live_items" (default off).

Official, the 3 recordings of mode 70 (Tower, Island, Skypark: 222 items laid, 221 taken):
- 12 to 14 fixed spots a map, each with an item from the match's start (the 3b 0a) to its end; a new one, drawn again,
  10.0 to 16.2 s after the last was taken (181 times, the middle 12.5).
- the kinds' shares: Damage Booster 83, Stimpack 45, Score Booster 41, Infinite Ammo 29, Ballistic Plate 24.
- taking one: GetFieldObject b3, then PickupWeapon b5 <entity> 03 <gun> <item> to everyone and the b4. The taker's
  game uses it by itself at once (UseThrowWeapon 9b 01 <gun>), answered f9 11 <entity> <gun> 01 to everyone, and
  f9 11 ... 00 when it ends, 20 s later (53 of 55 ends: 20.0 to 21.0). The Stimpack is kept in the slot until its key
  is pressed (Dec 22: of 47 taken 20 were used, 0.8 to 9 s later, 18 died with it, up to 68 s later, the recorder's own
  5 of 5 never used): then f9 10 <entity>, no end.
- Score Booster: the kill counts twice for the team too, the KillPlayer's team point is 2 (38 of 38; 1 in 258 of 258
  without). All of it is lost with the life: 4 of 4 kills after a respawn, inside the 20 s, gave 1.
- they lie 28 to 45 cm over the floor.
- Damage Booster: every pellet twice its damage (168 hits). Score Booster: twice the points (kills 200, assists 100).
  Ballistic Plate: the first 100 damage does nothing, everything after that half, for the rest of the life (185
  hits). Stimpack: 1 HP every 0.133 s, up to full HP, at most 20 s. Infinite Ammo: the magazine doesn't empty (the
  game's own part; ours stops counting the shots).
The spots on maps without a recording (Titan; Station's for Snowball) are path points far from each other: ours.
"""
from __future__ import annotations

import math
import random
import struct

MODES = (70, 69)
# (Dec 23, a tester: the same power-ups in the other one-weapon modes) Not the original's: only the two scripts above have
# the call. Match setting "live_items_modes" (off; true = all of these, or a list of modes): Pistol Match, Pistol TDM and
# CTF, Crossbow Battle, Team Sniper, Sniper Solo, Sniper Match, Rocket Battle.
EXTRA_MODES = (64, 67, 68, 65, 61, 71, 7, 62)
STIM, SCORE, AMMO, PLATE, DAMAGE = 5621, 5623, 5624, 5625, 5626
GUN_OF = {STIM: 234, SCORE: 300, AMMO: 301, PLATE: 302, DAMAGE: 303}
ITEM_OF = {g: i for i, g in GUN_OF.items()}
SHARE = {DAMAGE: 83, STIM: 45, SCORE: 41, AMMO: 29, PLATE: 24}
SLOT = 3
LASTS_S, STIM_STEP_S, STIM_MAX_S, PLATE_HP = 20.0, 0.133, 20.0, 100.0
AGAIN_S = (10.0, 16.0)
SPOTS_ELSEWHERE = 13
LIE_UP_CM = 40.0             # over a path point (it was 5: half in the floor on Outpost, some of them under it)
SPOTS = {
    1019: ((-977, -180, 18), (912, -180, 14), (-1890, 40, 1749), (400, 50, -3832), (33, 40, 3027), (2773, -53, -26),
           (3650, 80, -30), (1814, 31, -3189), (-2803, 40, -3046), (-3570, -110, 2255), (-3711, -110, 32),
           (2070, 40, 3534), (-3439, -80, -3380)),
    1014: ((-320, 910, -1232), (1653, 370, -246), (-592, 650, 3364), (478, 1090, 804), (-587, 610, -4124),
           (310, 260, 4509), (1398, 190, 5028), (-3309, 340, -401), (-360, 110, 2610), (-3082, 340, -2291),
           (-3745, 330, 1897), (1481, 270, 2924), (3398, 480, -2279), (1731, 580, -4138)),
    1005: ((-2120, 150, 620), (-153, 440, 2234), (-530, 440, -100), (-723, 440, -2470), (-818, 450, 1813),
           (1510, 80, -2970), (2269, 110, -70), (-768, 340, 4852), (1195, 240, 588), (-2018, 540, 3775),
           (2278, 80, 2111), (1320, 640, -2321)),
}


def in_mode(mode, settings: dict) -> bool:
    if settings.get("live_items", False) is not True:
        return False
    more = settings.get("live_items_modes", False)
    return mode in MODES or (mode in EXTRA_MODES and (more is True or (isinstance(more, (list, tuple)) and mode in more)))


# (Dec 23, a tester: a report in the modes that have them since today) As many as in Shotgun Match and as often,
# but the points furthest from each other are a map's corners: on the three recorded maps they have 0.68 to 0.78 of an average
# point's path points within 10 m, the official spots 0.84 to 1.02. Match setting "live_items_spread": "middle" = the
# middles of 13 equal parts of the map's paths instead (1.0 to 1.18). "live_items_spots": how many (4 to 40; unset = 13), also on
# the recorded maps, where the official ones come first.
SPREAD_NODES, SPREAD_ROUNDS = 600, 8


def _far_points(left: list, count: int, have=()) -> list:
    out = list(have) or [left[len(left) // 2]]
    near = [min(math.dist(p, q) for q in out) for p in left]
    while len(out) < min(count, len(left)):
        i = max(range(len(left)), key=near.__getitem__)
        out.append(left[i])
        near = [min(d, math.dist(p, left[i])) for d, p in zip(near, left)]
    return out


def _middle_points(left: list, count: int) -> list:
    left = left[::max(1, len(left) // SPREAD_NODES)]
    mid = _far_points(left, count)
    for _ in range(SPREAD_ROUNDS):
        parts = [[] for _ in mid]
        for p in left:
            parts[min(range(len(mid)), key=lambda i: math.dist(p, mid[i]))].append(p)
        mid = [tuple(sum(v) / len(part) for v in zip(*part)) if part else mid[i] for i, part in enumerate(parts)]
    return list(dict.fromkeys(min(left, key=lambda p: math.dist(p, q)) for q in mid))


def spots_for(map_id: int, nodes=(), spread=None, count=None) -> list:
    """The map's own spots, or path points as far from each other as they go."""
    try:
        count = max(4, min(40, int(count))) if count else None
    except (TypeError, ValueError):
        count = None
    own = [tuple(p) for p in SPOTS.get(map_id, ())]
    left = [tuple(p[:3]) for p in nodes or ()]
    if own and (not count or not left or count <= len(own)):
        return own[:count]
    if not left:
        return []
    if own:
        more = _far_points([(x, y + LIE_UP_CM, z) for x, y, z in left], count, own)
        return more
    pick = _middle_points if spread == "middle" else _far_points
    return [(x, y + LIE_UP_CM, z) for x, y, z in pick(left, count or SPOTS_ELSEWHERE)]


def new_state(map_id: int, nodes=(), spread=None, count=None) -> dict:
    """A match's items: spots = [[position, object lying there or None, when the next one comes]]."""
    return {"spots": [[p, None, 0.0] for p in spots_for(map_id, nodes, spread, count)], "objs": {}, "fx": {}}


def draw(rng=random) -> int:
    return rng.choices(list(SHARE), weights=list(SHARE.values()))[0]


def due(s: dict, now: float, place) -> list[bytes]:
    """The items whose time has come. place(item, pos) -> (object, message)."""
    out = []
    for i, spot in enumerate(s["spots"]):
        if spot[1] is None and now >= spot[2]:
            item = draw()
            obj, msg = place(item, spot[0])
            spot[1] = obj
            s["objs"][obj] = (i, item)
            out.append(msg)
    return out


def take(s: dict, obj: int, now: float):
    """The item index of a taken object, or None; its spot gets a new one later."""
    got = s["objs"].pop(obj, None)
    if got is None:
        return None
    if got[0] is None:                       # one a dead player left (live_stim_drops): no spot of the map's
        s.get("loose", {}).pop(obj, None)
        return got[1]
    s["spots"][got[0]][1:] = [None, now + random.uniform(*AGAIN_S)]
    return got[1]


# How they lie, from the recordings (every one tipped 90 degrees; the last three numbers differ, four of them here).
LIE = tuple(bytes.fromhex(h) for h in ("38b481daebc9", "1d9181da1f27", "e02781da5a6b", "1bd381dad5a3"))


# The pick kind (the u32 at 54). 4: its key, with the game's only text for one, "F - Swap to [ Damage Booster ]" (msg0000001, a
# ground gun's too); 5: walked over, no text (0x1400f6edf, 0x1403a1b74), as the trinitium. Match setting "live_items_touch".
# The game keeps the whole number at the object's +0x300 and looks at its low byte only (all four places), so the rest is
# free for what a launcher with "live_items_look" in its GAME_FIXES draws (Shotgun Match's own look is tied to mode 0x46 in the
# game: turning 0x14039ea80, twice the size 0x14038c16d, the glow 0x14038c472, the icon 0x14038c0f0): LOOK_MARK in the second
# byte = all of that in this mode too, with a colour for each kind, and the third byte its size in tenths. Any other
# launcher shows them as before.
# (0x53 there marks a drone box that can't be taken with three drones: login_flow.BOX_MARK.)
KEY_KIND, TOUCH_KIND, LOOK_MARK, LOOK_SIZE = 4, 5, 0x52, 3.0


def pick_kind(touch: bool = False, look=False) -> int:
    kind = TOUCH_KIND if touch else KEY_KIND
    if look is False or look is None:
        return kind
    try:
        size = float(look) if not isinstance(look, bool) else LOOK_SIZE
    except (TypeError, ValueError):
        size = LOOK_SIZE
    return kind | LOOK_MARK << 8 | max(5, min(60, round(size * 10))) << 16


def lay_msg(item: int, obj: int, pos, kind: int = KEY_KIND) -> bytes:
    """The laid item as recorded (64 bytes): tipped, taken with pick kind 4."""
    xyz = (int(max(-32768, min(32767, v))) for v in pos)
    return (b"\xb1\x06" + struct.pack("<HHQI3h", item, item, 0, obj, *xyz) + bytes.fromhex("0000ffbf0000")
            + random.choice(LIE) + bytes(14) + struct.pack("<IIBBI", 2, kind, 0, 1, 0))


# On the minimap (Dec 23). The game draws an icon for a lying object whose gun number (its +0x86) is 234 or 300 to 303
# (ironsight.exe 0x1402d48ec), in every mode, but gives a laid ITEM that number in Shotgun Match alone (0x14038c0f0, mode
# 0x46): in Snowball and everywhere else it stays 0, no icon. A dropped GUN (b1 00) has its number in every mode
# (0x14038b2c4). So a second object goes out with the item, MARK_DOWN_CM under it (the map shows no heights), only there for
# its icon, and is taken away with it. Match setting "live_items_mark" (off): true = that, the kind's own icon; "item" = the
# Trinitium item instead (give_type gamescore: the icon of the gift box and of Resource Takeover's trinitium, 0x1402d4a6d).
MARKED_BY_THE_GAME = (70,)
MARK_DOWN_CM, MARK_ITEM = 2500.0, 7007


def map_mark(item: int, obj: int, pos, style=True) -> bytes:
    at = struct.pack("<3h", *(int(max(-32768, min(32767, v))) for v in (pos[0], pos[1] - MARK_DOWN_CM, pos[2])))
    if style == "item":
        return (b"\xb1\x06" + struct.pack("<HHQI", MARK_ITEM, MARK_ITEM, 0, obj) + at + bytes(6)
                + bytes.fromhex("81da81daff7f") + bytes(14) + struct.pack("<IIHI", 2, 5, 0, 0))
    return (b"\xb1\x00" + struct.pack("<HHQB", GUN_OF[item], 0xFFFF, 0, 0) + struct.pack("<I", obj) + at
            + struct.pack("<3H", 0, 0, 0x4000) + bytes.fromhex("ff7f0000ff7f") + bytes(14)
            + struct.pack("<Ii", 2, -1) + bytes(6))


def marks(s: dict, new_id) -> list[bytes]:
    """The icons as the items are now: one for each new item, those of the taken ones away."""
    style, have = s.get("mark"), s.setdefault("marks", {})
    if not style:
        return []
    out = []
    for obj in [o for o in have if o not in s["objs"]]:
        out.append(b"\xb8" + struct.pack("<IBI", have.pop(obj), 6 if style == "item" else 0, 0))
    for obj, (i, item) in s["objs"].items():
        if obj not in have and (i is not None or obj in s.get("loose", {})):
            have[obj] = new_id()
            out.append(map_mark(item, have[obj], place_of(s, obj), style))
    return out


def place_of(s: dict, obj: int):
    i = s["objs"][obj][0]
    return s["spots"][i][0] if i is not None else s["loose"][obj][0]


# Used at once (Dec 23, a tester). The
# recorded way goes through slot 3: b5, the game uses it by itself, 9b 01, f9 11. The f9 11 alone does all there is to see
# (0x140318c80 sets the effect's bit and plays its sound, whatever is in the slots), so the object is taken away (b8, no b4: a b4
# puts a weapon item into an empty slot) and the f9 11 follows. Match setting "live_items_at_once" (off): true = the
# Ballistic Plate; "all" = the three boosters too. The Stimpack waits for its key in every case.
# What the taker reads (Dec 23, a tester). Match setting "live_items_line" (off): one chat line.
LINES = {STIM: "Stimpack: use it like a tactical grenade, it heals you over 20 seconds.",
         SCORE: "Score Booster: double points for 20 seconds.",
         AMMO: "Infinite Ammo: no reloading for 20 seconds.",
         PLATE: "Armor Plate: stops the next 100 damage, then halves damage for the rest of this life.",
         DAMAGE: "Damage Booster: double damage for 20 seconds."}


def at_once(item: int, setting) -> bool:
    return item == PLATE if setting is True else item != STIM if setting == "all" else False


def gone_msg(obj: int) -> bytes:
    return b"\xb8" + struct.pack("<IBI", obj, 6, 0)


def give_msg(entity: int, item: int) -> bytes:
    return b"\xb5" + struct.pack("<IBHHQBI", entity, SLOT, GUN_OF[item], item, 0, 0, 1)


def use(s: dict, entity: int, item: int, now: float) -> bytes:
    """It works from now on; the message for everyone."""
    fx = s["fx"].setdefault(entity, {})
    if item == STIM:
        fx[STIM] = [now + STIM_MAX_S, now + STIM_STEP_S]
        return b"\xf9\x10" + struct.pack("<I", entity)
    fx[item] = PLATE_HP if item == PLATE else now + LASTS_S
    return used_msg(entity, item, True)


def used_msg(entity: int, item: int, on: bool) -> bytes:
    return b"\xf9\x11" + struct.pack("<IHB", entity, GUN_OF[item], 1 if on else 0)


def has(s, entity: int, item: int, now: float) -> bool:
    fx = (s or {}).get("fx", {}).get(entity)
    if not fx or item not in fx:
        return False
    return True if item == PLATE else (fx[item][0] if item == STIM else fx[item]) > now


def damage(s: dict, target: int, attacker: int, dmg: float, now: float) -> float:
    """What a hit does with the shooter's booster and the plate of the one hit."""
    if has(s, attacker, DAMAGE, now):
        dmg *= 2.0
    if has(s, target, PLATE, now):
        fx = s["fx"][target]
        held = min(fx[PLATE], dmg)
        fx[PLATE] -= held
        dmg = (dmg - held) * 0.5
    return dmg


def tick(s: dict, now: float, hp_of, set_hp) -> list[bytes]:
    """The effects that end, and the stimpacks' healing. hp_of(entity) -> (HP, full HP), or None when dead or gone."""
    out = []
    for ent, fx in list(s["fx"].items()):
        hp = hp_of(ent)
        if hp is None:
            del s["fx"][ent]                 # its life is over, and so are its items (a new life is a new entity)
            continue
        for item in (SCORE, AMMO, DAMAGE):
            if item in fx and now >= fx[item]:
                del fx[item]
                out.append(used_msg(ent, item, False))
        stim = fx.get(STIM)
        if stim is not None:
            n = 0
            while stim[1] <= min(now, stim[0]):
                stim[1] += STIM_STEP_S
                n += 1
            if n and hp[0] < hp[1]:
                out.append(set_hp(ent, min(hp[1], hp[0] + n)))
            if now >= stim[0]:
                del fx[STIM]
    return out
