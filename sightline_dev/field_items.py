# SPDX-License-Identifier: AGPL-3.0-only
"""The game's field items (script/ingame_item_info.xml: what can lie on the map and be picked up),
for the test server !item command (Nov 21).

FIELD_ITEMS: index -> (the table's own name, its give_type). Two Korean names given in English (32825
suppressor, 32849 tactical laser). What a pickup does is the game's own (give_type: attach, weapon, drone,
ammo, ammo_full, gamescore, battlepoint, get_item, money, exp, throw)."""

FIELD_ITEMS = {
    3001: ('QUICK_SHOT', 'attach'),
    3002: ('HOLO', 'attach'),
    3003: ('ACOG', 'attach'),
    3004: ('QD SUPPRESSOR', 'attach'),
    3005: ('CLEAR SIGHT', 'attach'),
    3006: ('Detect SIGHT', 'attach'),
    3007: ('Monitor SIGHT', 'attach'),
    3008: ('Variant SCOPE', 'attach'),
    3009: ('Glow SIGHT', 'attach'),
    3010: ('HIT SIGHT', 'attach'),
    3011: ('LongEye', 'attach'),
    3012: ('RifleScope', 'attach'),
    3013: ('Viper', 'attach'),
    3014: ('POSP', 'attach'),
    3015: ('SCOUT', 'attach'),
    5001: ('FRAG_GRENADE', 'weapon'),
    5002: ('SEMTEX_GRENADE', 'weapon'),
    5003: ('REMOTE_BOMB', 'weapon'),
    5004: ('S_MINE', 'weapon'),
    5005: ('CLAYMORE', 'weapon'),
    5006: ('FLASH_GRENADE', 'weapon'),
    5007: ('STUN_GRENADE', 'weapon'),
    5008: ('SMOKE_GRENADE', 'weapon'),
    5009: ('THROWING_KNIFE', 'weapon'),
    5010: ('THROWING_TOMAHAWK', 'weapon'),
    5011: ('EXPLOSIVE_KNIFE', 'weapon'),
    5012: ('EMP GRENADE', 'weapon'),
    5013: ('SPRING MINE', 'weapon'),
    5014: ('DECOY GRENADE', 'weapon'),
    5015: ('INCENDIARY GRENADE', 'weapon'),
    5016: ('TEAR_GAS_GRENADE', 'weapon'),
    5018: ('HEALTH_GUN', 'weapon'),
    5233: ('HEALTH_GRENADE', 'weapon'),
    5501: ('SPYDRONE_OPERATION', 'drone'),
    5503: ('firefly', 'drone'),
    5505: ('jammerdrone', 'drone'),
    5535: ('strikerdrone', 'drone'),
    5536: ('bladedrone', 'drone'),
    5537: ('GORGONDRONE', 'drone'),
    5538: ('escortdrone', 'drone'),
    5539: ('LaWS', 'drone'),
    5541: ('observerdrone', 'drone'),
    5572: ('hellbird', 'drone'),
    5573: ('zeus', 'drone'),
    5574: ('metalreaper', 'drone'),
    5577: ('Crawler', 'drone'),
    5589: ('StormShield', 'drone'),
    5595: ('trophy', 'drone'),
    5621: ('STIMPACK', 'weapon'),
    5623: ('SCORE_BOOST', 'weapon'),
    5624: ('INFINITE_MAG', 'weapon'),
    5625: ('BALLISTIC_VEST', 'weapon'),
    5626: ('DAMAGE_BOOST', 'weapon'),
    7002: ('ammo_throw', 'throw'),
    7003: ('ammo_full', 'ammo_full'),
    7004: ('ammo_30', 'ammo'),
    7005: ('bonus_money', 'money'),
    7006: ('bonus_exp', 'exp'),
    7007: ('trinitum_small', 'gamescore'),
    7008: ('trinitum_medium', 'gamescore'),
    7009: ('trinitum_large', 'gamescore'),
    7010: ('trinitum_large2', 'gamescore'),
    7011: ('trinitum_large3', 'gamescore'),
    7012: ('ammo_30_box', 'ammo'),
    7013: ('ammo_90_box', 'ammo'),
    7014: ('ammo_full_box', 'ammo_full'),
    7015: ('battlepoint_100', 'battlepoint'),
    7016: ('ammo_1', 'ammo'),
    7017: ('ammo_2', 'ammo_full'),
    7018: ('trinitum_10', 'battlepoint'),
    7019: ('trinitum_20', 'battlepoint'),
    7020: ('trinitum_30', 'battlepoint'),
    7021: ('trinitum_50', 'battlepoint'),
    7022: ('trinitum_100', 'battlepoint'),
    7023: ('halloween_candy', 'get_item'),
    7024: ('chickentoy', 'get_item'),
    7025: ('ammo_1', 'ammo_full'),
    7026: ('spring_event', 'get_item'),
    7027: ('ammo_1', 'ammo'),
    7028: ('cursed_coin', 'get_item'),
    7029: ('brick_red', 'get_item'),
    7030: ('brick_blue', 'get_item'),
    7031: ('brick_yellow', 'get_item'),
    7032: ('brick_green', 'get_item'),
    7033: ('halloween_event', 'get_item'),
    7034: ('cyan_fire_drop', 'get_item'),
    9900: ('Barrier Activator', 'weapon'),
    31371: ('SR3', 'attach'),
    31372: ('HAMR', 'attach'),
    31374: ('M5 Sight', 'attach'),
    32705: ('Silencer .338', 'attach'),
    32824: ('ERO', 'attach'),
    32825: ('SUPPRESSOR (32825)', 'attach'),
    32845: ('DRO', 'attach'),
    32846: ('MRO', 'attach'),
    32847: ('PRO', 'attach'),
    32848: ('FRO', 'attach'),
    32849: ('TACTICAL LASER', 'attach'),
}

# !item list: the groups, a line each (chat lines stay under 127)
GROUPS = (
    ("sights and attachments", lambda i, gt: gt == "attach"),
    ("grenades, mines, knives, boosts", lambda i, gt: gt == "weapon"),
    ("drones", lambda i, gt: gt == "drone"),
    ("ammo", lambda i, gt: gt in ("ammo", "ammo_full", "throw")),
    ("trinitium and points", lambda i, gt: gt in ("gamescore", "battlepoint", "money", "exp")),
    ("event items", lambda i, gt: gt == "get_item"),
)


def ranges(ids) -> str:
    """5001-5016, 5018: runs of ids written short"""
    ids = sorted(ids)
    out, start, prev = [], None, None
    for i in ids + [None]:
        if start is not None and (i is None or i != prev + 1):
            out.append(str(start) if start == prev else "%d-%d" % (start, prev))
            start = None
        if i is not None and start is None:
            start = i
        prev = i
    return ", ".join(out)


def list_lines() -> list[str]:
    out = []
    for label, keep in GROUPS:
        ids = [i for i, (_n, gt) in FIELD_ITEMS.items() if keep(i, gt)]
        if ids:
            out.append("%s: %s" % (label, ranges(ids)))
    return out
