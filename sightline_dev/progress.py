# SPDX-License-Identifier: AGPL-3.0-only
"""Player progression: level, XP, GP, owned guns, missions (Oct 24).

Original style: a player starts at level 1 with the starter guns and a GP head
start, earns XP and GP in every match (the game's own per-mode numbers,
mode/gamemode_info.xml), buys guns with GP at the shop's prices, and owning a
gun gives its skins except the rare ones (skin grade 4 and up). Skins with an
unlock rule in item_list.xml need it met: Gold (unlock 6) the gun's Mastery V
challenge, Nebula (unlock 7) weapon level 100. Levels pay the rewards of
player_level_up_info.xml (GP, items; the random boxes as GP for now).

Weapon levels (item_level_info.xml): every gun starts at level 1 and earns
weapon exp from kills with it (100 a kill, +50 for a headshot, as the
official servers paid); its attachments come with its levels (the level 1
ones at once, the rest as it levels up, up to level 38 or so).

Missions, all from one engine fed with match events:
  daily     the game's own daily missions (challenge_info.xml daily_a/b/c),
            a few picked per day (the same for everyone)
  challenge the game's weapon and weapon-type challenges, in their chains
            (basic ones active from the start, then next_challenge_index)
  custom    missions from data/missions.json, written by hand (title, action,
            count, conditions, reward, repeat daily/weekly/once)

Only for the accounts listed in match_settings.json "progression":
{"accounts": [1, ...]} ("all" = everyone); everyone else keeps everything
unlocked as before. The state is kept on the main server in data/progress.json;
a regional server asks the main one (regionlink.py).

Game data: progression_data.json (tools/build_progression_data.py).
"""
from __future__ import annotations

import datetime as _dt
import json
import os
import sys
import re
import threading
import time

from .shared import shared
from . import datadir

try:
    from . import weaponrec as _weaponrec      # Records > Weapons (the match's per-gun numbers)
except ImportError:                            # loaded on its own (tools)
    _weaponrec = None

HERE = os.path.dirname(os.path.abspath(__file__))
DATA_PATH = os.path.join(HERE, "progression_data.json")
# Everyone's progress starts again once when this changes (Store._fresh_start)
FRESH_START = "2026-10-26"     # Oct 26, the owner's report
STATE_PATH = datadir.path("progress.json")
MISSIONS_PATH = datadir.path("missions.json")

DEFAULTS = {
    "accounts": [],            # account ids with progression on, or "all"
    # Oct 27, for testing: these accounts own
    # every item (hidden and staff ones too), every attachment on any gun;
    # their levels, battle pass and missions go on as usual
    "unlock_all_accounts": [],
    "start_gp": 50000,         # the head start
    "rare_grade": 4,           # skins of this grade and up don't come with the gun
    "xp_rate": 1.0,            # multipliers on the game's own numbers
    "gp_rate": 1.0,
    # how many of each a day. The Daily Contracts window has six places and
    # the official server filled them all (daily_a to daily_f, one each, in
    # the recordings), but d-f are the Ranked Match ones, and ranked modes are
    # only in custom rooms here (!mode tdmrank): two each of a-c instead
    # (Nov 10; the
    # window lists them in order, popup_today_mission.gfx Init).
    "daily": {"daily_a": 2, "daily_b": 2, "daily_c": 2},
    "box_gp": {"93853001": 4800, "93863001": 15000},     # boxes paid out as GP for now
    "default_box_gp": 5000,
    "log_keep": 40,
    # Nov 11, the owner's pick (a player): AI Team Deathmatch (Easy 17, Normal 18; bots only) gives its
    # win XP and GP and nothing else: no achievements, challenges, contracts
    # or weapon exp. [0] = these count everything again.
    "xp_gp_only_modes": [17, 18],
    "weapon_xp_kill": 100,     # weapon exp for a kill with the gun
    "weapon_xp_headshot": 50,  # on top, for a headshot kill
    # Nov 27 (a player): weapon exp came from player kills only, and the EMP MSGL (3 damage) and the Wolverine
    # EMP bazooka (8) are drone killers with 100 weapon levels each. A drone shot down with a gun gives it this much
    # weapon exp (before weapon_xp_rate); 0 = none, as before.
    "weapon_xp_drone": 0,
    # Oct 25 plan (the owner, from the vote): every gun and attachment from day
    # one; skins are earned. Gold keeps the official grind (Mastery V, 1,000
    # kills); Nebula (weapon level 100, official 685,800 weapon exp, ~6,800
    # kills) takes a quarter of the weapon exp: x4 per kill, ~1,700 kills.
    # Oct 26 evening, the owner: progression half as fast ("reduce progression
    # speed"; a player: K2C level 14 after ~100 kills), the battle pass as it is
    "weapon_xp_rate": 2.0,
    # Oct 26, the owner: guns are bought with GP again (the fresh start of
    # 2026-10-26, to test every unlock system); attachments come with weapon
    # levels. Skins stay earned (free_skins 0), as voted.
    "all_guns": 0,             # 1: every gun and every attachment owned
    # with all_guns: 0 = a gun's skins are earned (Gold, Nebula, boxes, the
    # shop, battle pass, rewards); 1 = the non-rare ones come with the gun
    # as in the stand-in system (~2,500 more items: a slower lobby load)
    "free_skins": 0,
    # Oct 28, the owner: an attachment skin the player has goes on at any weapon
    # level (attachment_allowed); 0: it waits for the level, like the plain one
    "skins_any_level": 1,
    "no_duplicates": 1,       # 1: boxes never give an item the player has
    # Nov 6, the owner's pick (a player: the passes' Community Boxes run dry
    # after ~2 passes, then each pays 5,000 GP): an emptied box listed in
    # box_pool.json gives one of its hard-to-get items the player lacks
    # (ranked RS skins, event-challenge skins); GP only once none is left
    "box_pool": 1,
    "box_skin_is_gun": 1,     # 1: owning any skin of a gun counts as having the plain gun in a box draw
    # Nov 29, a player's report. 1: with no_duplicates, a box draws only items while it has one the player lacks (its GP / chip
    # rows sit out), then pays GP as now. Off until the owner picks it (board).
    "box_gp_last": 0,
    # Nov 29, the owner. N: with no_duplicates, the Nth open in a row of
    # the same box that gave no gun skin draws only gun skins the player lacks (any lacking item once none is left;
    # st["box_pity"][box] counts the opens since its last gun skin). 0: off. Live: progression "box_pity": 5.
    "box_pity": 0,
    # Dec 2, the owner: a report (a guaranteed good drop by the 11th open, and a
    # bigger show for it). 1: the pity open draws only the best-grade gun skins the player still lacks in that box
    # (the highest skin grade among them, progression_data weapons skins [item, grade, ...]); 0: any lacking gun skin
    # as before. Test server trial with box_pity 11.
    "box_pity_best": 0,
    # Nov 29, the owner's report. 1: with no_duplicates, a box with no item left the player lacks (after the pool) gives
    # instead another store box with one they lack, no dearer than this one in the same currency (into Storage,
    # shown as the drop); GP only when there is none. 0: off. Live: progression "box_swap": 1.
    "box_swap": 0,
    # Nov 30 (a player; the owner Nov 29): skins whose Conditions
    # name a box got rows in it (tools/box_condition_adds.json); 38 of them had no store goods, so the launcher gets
    # new hidden goods for them. Until that launcher is the public one, random draws leave those rows out. 1: drawn.
    "box_pending_goods": 0,
    # Nov 29, the owner's report: weapon EXP bonus in percent for the revival's own skins
    # (Revival camos, Diamond, Deep Space); 0: their own bonus only. Live: progression "revival_wexp_bonus": 50.
    "revival_wexp_bonus": 0,
    # Dec 1 (a player's idea, the owner): the revival skins' weapon EXP bonus by their grade instead, as
    # the game's own skins have it ({grade: percent}: orange 3 -> 15, pink 4 -> 20, purple 5 -> 30; a grade not
    # listed gets none). Empty: revival_wexp_bonus for all of them. The Revival camos' grades are progression_data
    # revival_camos "grade"; the Diamond is pink (tools/revival_diamond.GRADE), Deep Space purple.
    "revival_wexp_tiers": {},
    # Dec 1: these three were read with settings().get but were not listed here, so settings() dropped them and
    # match_settings could never change them (the Vault Case stayed shut, the 10+1 bundles kept selling)
    "vault_case": 0,           # 1: the Revival Vault Case is on sale (tools/vault_case.py)
    "sell_box_bundles": 1,     # 0: the store's "... Box 10+1" packages don't sell
    # (Dec 23) which packages of ten or more of one box sell (the 10+1 ones, the Costume Box Package, the Collection Box 10):
    # 1 all, 0 none, a list of goods only those. One that doesn't isn't given as a gift either and isn't on the store's list
    # the server sends (login_flow.shop_showcase_msg); who has one opens it as before. 1 in the original copy.
    "sell_box_packs": 1,
    "pass_boost_backpay": 1,
    # Dec 1 (a player; the owner: yes): a drone tutorial step ("Offence / Operation drone experience",
    # "Use a Blade Drone once") starts with the uses of that drone the player already has (its own drone chain,
    # e.g. Slash for the Blade Drone), so it finishes when it unlocks instead of popping up later as a "first use"
    "drone_tutorial_credit": 1,
    "chips_daily": 10,         # chips for a finished daily mission
    "chips_chain": [5, 10, 20, 30, 50],   # chips per challenge, by its step in its chain
    # old battle pass rewards filed per level reached (Oct 25); 0 since the
    # battle pass screen works (Oct 26): the passes pay their own steps
    "battle_pass_per_level": 0,
    # the battle pass screen (Oct 26, the owner): the 13 old passes, one at a time; a
    # new one every pass_rotate_days, or the one picked with /pass
    "battle_pass": 1,
    "pass_rotate_days": 14,
    # (Dec 18) the order the passes take turns in: "rotation" = 4-16 then 1-3 (Oct 26, as before);
    # "game" = 1-16, the order the game ran them in (operation_info.xml dates: Ground Zero Jul 2019 ... Hidden Depths
    # Jun 2024, one at a time for 61-160 days, 94 typical). "pass_start" ("YYYY-MM-DD", UTC; "" = PASS_EPOCH, Oct 26):
    # the day the first pass of the order begins. "pass_pick" 0: no /pass picks (the 2021 screen had no picker; an
    # admin still may), and a pick made before is set aside; 1 = as before.
    "pass_order": "rotation",
    # (Dec 18) the Battle Pass challenges of seasons 1-3 (challenge_info.xml "operation_pass", 182:
    # GP / chips; tools/patch_pass_challenges.py): a season's challenges are on while its pass is the player's pass.
    # 0 = none (main, as before); on in the original copy.
    "pass_challenges": 0,
    "pass_start": "",
    "pass_pick": 1,
    "pass_point_rate": 2.0,    # pass points per match XP (a step is 2,000)
    "pass_premium": 1,         # 1: every step pays (the premium pass for all)
    "pass_pay_all": 1,         # 1: unpaid steps of every pass pay, not only the current one (Nov 29)
    # a finished pass (every step reached) puts the player on the next one
    # not finished, in rotation order (Nov 11); 0: they stay
    "pass_auto_next": 1,
    "pass_filler_gp": 1000,    # a step whose reward can't be kept (a costume package of free pieces...) pays this GP
    # a pass's "completed" emblem (operation_info.xml complete_reward, passes 5-16) once every step is reached
    # (Dec 18: never paid before); 0 = off
    "pass_complete_reward": 1,
    # GP traded for chips (Oct 29, the owner): chat !chips N
    # takes N x this GP for N chips, one way (the CHIP Store sells GP the
    # other way at 333-667 GP a chip, so there's no loop); 0 = off
    "gp_per_chip": 2000,
    # the store's CHIP packs (CHIP_PACKS) for GP at that same rate (Dec 17 ask; they cost W Coin, real money, in the
    # original and are never sold for any); off until the launcher's store lists them with their GP price
    "chip_packs_for_gp": 0,
    # the store's Functional items (FUNCTIONAL_GP: record resets, EXP / GP / Battle Pass boosts) for GP; they cost W Coin
    # in the original and are never sold for any; off until the launcher's store lists them with their GP price
    "functional_for_gp": 0,
    # the daily login calendar (Oct 26 evening, the owner):
    # one day of connection_reward.xml's 28-day calendar a day, into Storage
    "login_rewards": 1,
    # which 28 days: "" the game's own, "d56" an earlier decision's table, "boxes"
    # the owner's pick (GP days and random boxes, login_calendar)
    "login_calendar": "",
    # play time rewards (Oct 28, the owner): the
    # steps of playtime_reward.xml (connection_type 0), our rewards, into
    # Storage (add_playtime). [minutes, "gp", amount] or [minutes, "goods", id]
    "playtime_rewards": 1,
    # (Dec 18) the day's play time rewards per weekday: playtime_reward.xml has a
    # row set of its own for each day of the week (date 0-6, the same 30/60/90/120 min; the amounts were the official
    # server's, never in the files). {"sat": 2, "sun": 2} files each day step's reward that many times on those UTC
    # days (a weekend double); {} (default) = every day alike, as before. Not in the original copy: nothing shows the
    # original paid weekdays differently.
    "playtime_weekday_rate": {},
    # (Dec 18) pass steps pay the game's own reward where the Revival swapped it
    # progression_data "pass_game_rewards", tools/patch_pass_game_rewards.py: passes 11-16's Battle Pass Boost
    # instead of the Revival Crate, the original passes 1-3's 3-30 day rentals instead of a Community Box (with
    # "timed_items"). 0 = as before (main); on in the original copy.
    "pass_game_rewards": 0,
    # (Dec 18) the special modes count under their own challenge words (progress.OWN_MODE_KEYS): Pistol
    # Match wins no longer move the Secure Point ones. 0 = as before (main); on in the original copy.
    "own_mode_words": 0,
    "second_mission_challenge": 0,     # 1: the second Mission's achievement can be earned (SECOND_MISSION)
    "ranked_as_snd": 0,            # 1: a Ranked or queued Clan Match pays and counts as Search and Destroy Classic (RANKED_AS_SND)
    "playtime_steps": {
        "day": [[30, "gp", 1000], [60, "gp", 1500], [90, "goods", 94112002], [120, "goods", 94142002]],
        "week": [[180, "gp", 3000], [240, "goods", 93853001], [300, "gp", 5000],
                 [360, "goods", 94142002], [420, "goods", 93863001]],
        # 25 h: a Costume Box and 15,000 GP (Nov 20; the owner's
        # pick box_up: it was the only monthly step worth less than the one before it)
        "month": [[600, "gp", 10000], [900, "goods", 93863001], [1200, "gp", 15000],
                  [1500, "goods", 95333001], [1500, "gp", 15000], [1800, "gp", 25000]],
    },
    # the remade passes 1-3 (Oct 26): only a game with a newer launcher's
    # steps can show them (an older one hid the pass panel and crashed on the
    # pass screen, the owner's test): 0 = admins only (!pass 1 from an admin),
    # 1 = everyone, once that launcher is out
    "remade_passes": 1,                # on with a newer launcher for everyone (Oct 26)
    # Dec 8 (the owner): passes 1-3 as the game had them
    # (progression_data "operations_original", tools/original_passes.py) in place of the 100-step remake; on once the
    # launcher whose step slot shows them is out (an older one would show the remake's steps)
    "original_passes": 0,
    # Dec 17 (our fix-reuse audit of the ranked contracts fix): the Resource Takeover and Gun Game
    # contracts (90004, 90126, 90115, 90121: 4 of daily_a's 16) drawn too, now that both modes count. 0 = as before.
    "daily_all_modes": 0,
    # Dec 17: the level-1 reward "Steam Freemium Package #2" (95183001) is a package the
    # game opened into 19 goods (packageitem_info.xml), most of them 7-day rentals. Without a table for it Storage
    # filed it as 5,000 GP. 1: Storage opens it from progression_data "level_packages" (tools/patch_level_packages.py:
    # its permanent goods, its GP and its timed boosts; the 7-day skins, bullets and throwables left out, as rentals
    # don't exist here). 0: 5,000 GP as before. On in the original copy.
    "level_packages": 0,
    # Dec 18: the game's level-1 reward (player_level_up_info.xml "Lv1": the Steam Freemium
    # Package #2 95183001 and 30,000 GP 90013107; 50,000 GP with the package's 20,000) was never paid: an account
    # starts at level 1 and add_xp pays the levels reached after it, so row 1 had no moment to be paid in. The game's
    # level is 1 + the rows whose target_exp is reached (as the official wallet shows: 28,993 XP = level 21), so a
    # level-N row is the reward for being level N, and level 1's is the start. 1: a new account gets it in Storage
    # (with "level_packages" the package opens into what it holds). 0: as before (start_gp stands in for it). On in
    # the original copy, with start_gp 0: the game data has no head start of its own.
    "level1_at_start": 0,
    # Dec 17: timed (rental) items. The game gave 1-90 day goods as rewards only (boxes,
    # packages, the login calendar, event challenges; none was sold). 1: they are given for their time
    # (progression_data timed_* tables, tools/patch_timed_goods.py), kept as st["timed"] {item: end}, owned until the
    # end and swept at sign-in and at each match's award. 0: as before (left out, or the item for good).
    "timed_items": 0,
    # Dec 23: 1: every box draws from the game's own table (original_boxes.json, tools/original_boxes.py: its rows, its
    # weights, its rentals and boosts), none of the skins we put into boxes, nothing it lists held back (the Specter and
    # the White Alien Backpack, which are then the accounts' that drew them only). 0: our boxes. On in the original copy.
    "original_boxes": 0,
    # (Dec 23) the store's own listings our tables left out (original_goods.json, tools/original_goods.py),
    # at the game's prices. The buy box offers every goods the game shows, a gun "1 Day" for 4,200 GP next to its permanent
    # one, 81 guns, ammo types and pistols and 21 emotes for a week; pressing Buy got "aren't sold on this server". 1: they
    # are sold: a rental for its time ("timed_items"), bought again it runs longer; the others for good. 0: as before (the
    # Revival's launcher hides them). On in the original copy.
    "rentals_sold": 0,
    # (Dec 23) 1: every inventory has all characters, outfit parts, emotes, drone looks, charms and reticles, and
    # a sight's camos with the sight (as before). 0: a new account has the game's own start (default_item.xml: four
    # characters, 19 outfit parts, three emotes, 19 drones, every perk) and buys, wins or earns the rest, which the store
    # lists for GP and CHIPs; weapon levels give the plain sights and barrels, as the game's do. 0 in the original copy.
    "gear_free": 1,
    # (Dec 23) 1: every account has the four special bullets for good (Oct 27: FREE_BULLETS). 0, with "timed_items": they are
    # rented, as in the game: its store lists them for a day (1,100 GP) or 30 days (29,700 GP) and never for good, a new
    # account has two of them for a week, boxes give them for 1 to 7 days, and "Buy Bullets" was a challenge. (A gun's level 1
    # names all four, but only as what goes on it: everything else those levels list costs nothing.) 0 in the original copy.
    "bullets_free": 1,
    # (Dec 23) how many of the ten loadouts a new account has open. loadout_info.xml: 1 to 3 are free, 4 to 10 cost 50
    # each, and the game asks for them in CHIPs, one after the other (buy_loadout). 10: all are open, as before. 3 in the
    # original copy. Accounts from before keep all ten.
    "loadout_slots": 10, "loadout_slot_chips": 50,
    # the Daily Store (Oct 26, the owner: the rotating shop with its Refresh
    # button): 2 items a day from daily_shop_info.xml, priced in chips (its
    # W-coin price / daily_store_wcoin_per_chip); Refresh costs chips, as on
    # the official server (10). The game checks a Daily Store price against
    # the wallet's cash, so the wallet shows the chips as cash too.
    "daily_store": 1,
    "daily_store_refresh_chips": 10,
    "daily_store_wcoin_per_chip": 100,
    "cash_is_chips": 1,
    # skins by rarity (Oct 26, the owner): the store sells common skins for GP and
    # the rarer ones for chips, as the game lists them; the top grade only
    # from boxes (the ones no box had go into legendary_box), and Gold and
    # Nebula only by earning them (Mastery V, weapon level 100)
    # free Funding Boxes (Oct 26, the owner: the chip and gold daily boxes back,
    # for good, the chip one every 3 days): the store's supply box panel
    # lists them with a timer; claimed, one goes into Storage, the game opens
    # it by itself (the game's own odds) and the timer starts again
    "funding_boxes": 1,
    "funding_gp_box": 93663001,        # GP Funding Box (300-9,600 GP)
    "funding_gp_days": 1,
    "funding_chip_box": 93053001,      # CHIP Funding Box (3-100 chips)
    "funding_chip_days": 3,
    "skin_rarity_rules": 1,
    "box_only_grade": 5,
    "legendary_box": 93393001,         # Special Weapon Box (500 chips)
    "legendary_weight": 300,           # each, against the box's 107,375 (~15 % for one of them)
    # Oct 26, the owner: a report (their pick:
    # double the rare skins): in every random box, a skin of this grade or
    # up weighs this many times its random_box_info.xml weight
    "rare_drop_grade": 4,
    "rare_drop_boost": 2,
    # with all_guns: the game is told every gun is at its top weapon level, so
    # it locks no attachment or slot ("Weapon Level 23 required", a padlock on
    # a slot: Oct 25, the owner and a player). The real weapon exp and level
    # are kept here (Nebula at level 100) and shown with /level.
    "show_max_weapon_level": 1,
}

# Kept across a hot reload (login_flow reloads this module): a purchase
# and a match award running on either side of a reload still take turns.
_lock = globals().get("_lock") or threading.RLock()
_DATA = None                       # (file key, the doc), replaced in one go

# How long a file read here is trusted before its mtime is checked again.
# The equip filters ask for the game data and the match settings hundreds of
# times a second, and each ask was an os.stat under the server's lock: on
# North America (Nov 13, lock_held) progress.data's stat
# was 41% of the lock's held samples and _match_settings' 20%. Neither file
# changes during a match (a settings change comes with a deploy), so half a
# second late is fine.
TRUST_SECONDS = 0.5
_CHECKED: dict = {}                # path -> monotonic time of its last stat


def _fresh(path: str) -> bool:
    """The file at path was checked less than TRUST_SECONDS ago."""
    return time.monotonic() - _CHECKED.get(path, -1e9) < TRUST_SECONDS


# ---------------------------------------------------------------- game data
# goods -> item as shop_info.xml has it (item = goods // 10000); rank_reward.xml gives 85120001 to Platinum and
# 85130001 to Diamond, though items 8512 / 8513 are named Diamond / Platinum: kept as the game had it
SEASON_TAG_GOODS = {85090001: (8509, "Season Bronze"), 85100001: (8510, "Season Silver"),
                    85110001: (8511, "Season Gold"), 85120001: (8512, "Season Platinum"),
                    85130001: (8513, "Season Diamond"), 85140001: (8514, "Season Master")}


# (Dec 18) the real Ranked seasons' rewards (item_list.xml / localization: "Obtained as a reward for Ranked
# Season N"): per season a dog tag (itemslot 17) and an emblem (itemslot 15) by tier, Bronze .. Master, and from
# season 5 a title (itemslot 16) by the season's Solo ranking: First, Second, Third Place, Top 10, Top 50, Top 100,
# Participant. Goods = item * 10000 + 1 (shop_info.xml, is_show true, price 0; not in the built goods table).
RANKED_SEASON_SETS = {
    "tags": {4: range(8542, 8548), 6: range(8551, 8557), 7: range(8558, 8564), 9: range(8567, 8573)},
    "emblems": {4: range(12231, 12237), 6: range(12260, 12266), 7: range(12272, 12278), 9: range(12295, 12301)},
    "titles": {5: range(14303, 14310), 6: range(14330, 14337), 7: range(14340, 14347)},
}


def _ranked_set_goods() -> dict:
    out = {}
    for kind, sets in RANKED_SEASON_SETS.items():
        for season, items in sets.items():
            for i, item in enumerate(items):
                out[int(item) * 10000 + 1] = (int(item), f"Ranked Season {season} {kind[:-1]} {i + 1}")
    return out


def data() -> dict:
    global _DATA
    cur = _DATA
    if cur is not None and cur[0][2] == DATA_PATH and _fresh(DATA_PATH):
        return cur[1]
    try:
        st = os.stat(DATA_PATH)
    except OSError:
        return {}
    _CHECKED[DATA_PATH] = time.monotonic()
    key = (st.st_mtime, st.st_size, DATA_PATH)
    if cur is None or cur[0] != key:
        with open(DATA_PATH, encoding="utf-8") as fh:
            doc = json.load(fh)
        doc["_levels"] = [t for _l, t, _r in doc.get("levels", []) if t > 0]
        # Dec 17: the ranked season dog tags (rank_reward.xml goods 85090001-85140001, shop_info is_show false, so
        # not in the built goods table): rewards only, never sold
        for _g, (_i, _n) in list(SEASON_TAG_GOODS.items()) + list(_ranked_set_goods().items()):
            doc.setdefault("goods", {}).setdefault(str(_g), {"kind": "item", "item": _i, "amount": 1, "price": 0,
                                                             "name": _n})
        doc["_level_rewards"] = {lv: rew for lv, _t, rew in doc.get("levels", [])}
        doc["_skin_gun"] = {}
        doc["_base_gun"] = {}
        for gid, w in doc.get("weapons", {}).items():
            doc["_base_gun"][w["base"]] = int(gid)
            for skin in w.get("skins", []):
                doc["_skin_gun"][skin[0]] = int(gid)
        doc["_goods_gun"] = {}
        for g, w in doc.get("weapons", {}).items():
            if not w.get("price"):
                continue                     # not sold for GP (starter guns, test guns)
            # only the permanent goods (shop_info maintenance "meterrate"):
            # the rentals ("period", e.g. AK-12 1012001 at 4,200 GP) are not
            # sold, as owning here is for good
            if w.get("goods"):
                doc["_goods_gun"][int(w["goods"])] = int(g)
        doc["_challenges"] = {c["index"]: c for c in doc.get("challenges", [])}
        # each challenge's step in its chain (1 = the first), for its chips
        prev = {c["next"]: c["index"] for c in doc.get("challenges", []) if c.get("next", 0) > 0}
        steps = {}
        for idx in doc["_challenges"]:
            n, cur, guard = 1, idx, 0
            while cur in prev and guard < 50:
                cur, n, guard = prev[cur], n + 1, guard + 1
            steps[idx] = n
        doc["_chain_step"] = steps
        doc["_gp_by_goods"] = {int(g): int(a) for a, g in doc.get("gp_goods", {}).items()}
        doc["_gated_families"] = {int(f) for wl in doc.get("weapon_levels", {}).values()
                                  for f in (wl.get("families") or {})}
        fam = (doc.get("attachments") or {}).get("family") or {}
        doc["_starter_attachments"] = {int(i) for i in doc.get("starter", []) if str(i) in fam}
        doc["_level_given"] = {int(x) for wl in doc.get("weapon_levels", {}).values()
                               for x in (wl.get("rewards") or {}) if str(x).isdigit()}
        doc["_earned_attachments"] = {int(i) for i in (doc.get("attachments") or {}).get("earned", [])}
        cust = doc.get("custom") or {}
        # (Dec 26) "earn" was made on Oct 27, from the challenges of that day. The Mode tab's ("operation": Team MVP,
        # Team Deathmatch God ...), added on Nov 4, had no row: 28 emblems and titles were paid into Storage, and
        # unearned_custom took them out of the inventory again. Every challenge that pays one counts now, so one
        # added later can't be forgotten either.
        earn = cust.setdefault("earn", {})
        given = {str(i) for i in cust.get("starter", [])}
        for c in doc.get("challenges", []):
            for g in c.get("reward") or []:
                item = str((doc.get("goods", {}).get(str(g)) or {}).get("item"))
                if item in given and c["index"] not in earn.setdefault(item, []):
                    earn[item].append(c["index"])
        doc["_custom_starter"] = {int(i) for i in cust.get("starter", [])}
        doc["_custom_earn"] = {int(i): {int(c) for c in cs} for i, cs in (cust.get("earn") or {}).items()}
        doc["_custom_hidden"] = {int(i) for i in cust.get("hidden", [])}
        bo = doc.get("boosts") or {}
        doc["_boost_items"] = {int(i): (k, int(pct)) for i, (k, pct) in (bo.get("items") or {}).items()}
        doc["_boost_goods"] = {int(g): (int(i), int(sec)) for g, (i, sec) in (bo.get("goods") or {}).items()}
        doc["_skin_wexp"] = {int(i): int(pct) for i, pct in (bo.get("skin_wexp") or {}).items()}
        cur = _DATA = (key, doc)
    return cur[1]


SETTINGS_PATH = datadir.path("match_settings.json")
_settings_cache: dict = {}


def _match_settings() -> dict:
    """data/match_settings.json, read here (not through login_flow, so the
    update service can use this module on its own)."""
    if "doc" in _settings_cache and _settings_cache.get("key", (0, 0, None))[2] == SETTINGS_PATH \
            and _fresh(SETTINGS_PATH):
        return _settings_cache["doc"]
    try:
        st = os.stat(SETTINGS_PATH)
    except OSError:
        return {}
    _CHECKED[SETTINGS_PATH] = time.monotonic()
    key = (st.st_mtime_ns, st.st_size, SETTINGS_PATH)
    if _settings_cache.get("key") != key:
        try:
            with open(SETTINGS_PATH, encoding="utf-8") as fh:
                doc = json.load(fh)
        except (OSError, ValueError):
            doc = _settings_cache.get("doc", {})
        _settings_cache.update(key=key, doc=doc if isinstance(doc, dict) else {})
    return _settings_cache["doc"]


def _setting(key: str, value):
    """One "progression" setting in the type of its default; the default
    when it can't be read."""
    d = DEFAULTS[key]
    try:
        if key == "accounts":
            if value == "all":
                return value
            return [int(a) for a in value] if isinstance(value, list) else d
        if key == "unlock_all_accounts" and value == "all":
            return value
        if key == "sell_box_packs" and isinstance(value, list):
            return [int(g) for g in value]
        if isinstance(d, dict):
            return {str(k): int(v) for k, v in value.items()} if isinstance(value, dict) else d
        if isinstance(d, list):
            return [int(v) for v in value] if isinstance(value, list) and value else d
        if isinstance(d, float):
            return float(value)
        if isinstance(d, str):
            return str(value) if isinstance(value, str) else d
        return int(value)
    except (TypeError, ValueError, AttributeError):
        return d


# (Dec 16: settings rebuilt for every attachment checked, under the bots' lock) kept while _match_settings
# gives the same document (it is read again only when the file changes)
_SETTINGS_KEPT: list = [None, None, None]     # the document, a copy of its "progression" block (compared: a block
                                              # changed in place counts), the settings made from them


def settings(ms: dict | None = None) -> dict:
    """The "progression" block of match_settings.json over DEFAULTS. A block
    that is not an object, or a value of the wrong type, is ignored: these
    are read for every account on every lobby, so they must never raise."""
    if ms is None:
        doc = _match_settings()
        prog = doc.get("progression") if isinstance(doc, dict) else None
        if (_SETTINGS_KEPT[2] is not None and _SETTINGS_KEPT[0] is doc
                and _SETTINGS_KEPT[1] == (dict(prog) if isinstance(prog, dict) else prog)):
            return dict(_SETTINGS_KEPT[2])
        out = _settings_now(doc)
        _SETTINGS_KEPT[:] = [doc, (dict(prog) if isinstance(prog, dict) else prog), out]
        return dict(out)
    return _settings_now(ms)


def _settings_now(ms) -> dict:
    out = dict(DEFAULTS)
    prog = ms.get("progression") if isinstance(ms, dict) else None
    if isinstance(prog, dict):
        for k, v in prog.items():
            if k in DEFAULTS:
                out[k] = _setting(k, v)
    return out


def enabled(account_id: int, ms: dict | None = None) -> bool:
    try:
        acc = settings(ms).get("accounts")
        if acc == "all":
            return True
        return int(account_id) in set(acc or [])
    except Exception:
        return False


def level_for(xp: int) -> int:
    """Level 1 to 1000: one up for every level whose total XP is reached."""
    lv = 1
    for target in data().get("_levels", []):
        if xp >= target:
            lv += 1
        else:
            break
    return min(lv, 1000)


def level_floor(level: int) -> int:
    """Total XP at which a level starts."""
    levels = data().get("_levels", [])
    return levels[level - 2] if 2 <= level <= len(levels) + 1 else 0


# ---------------------------------------------------------------- the store
def _today(now: float | None = None) -> str:
    return _dt.datetime.fromtimestamp(now if now is not None else time.time(), _dt.timezone.utc).strftime("%Y-%m-%d")


def _week(now: float | None = None) -> str:
    y, w, _d = _dt.datetime.fromtimestamp(now if now is not None else time.time(), _dt.timezone.utc).isocalendar()
    return f"{y}-W{w:02d}"


class Store:
    """All accounts' progress in one JSON file, written atomically, with the
    copy before the last save kept as <file>.bak.

    A file that can't be read is never written over: it is moved aside to
    <file>.bad-<time> and the .bak is used. With neither readable the store
    is read-only (save raises) until someone puts a good file back, so a typo
    in a hand edit or a file cut short by a crash can't wipe everyone.
    readonly=True (the update service) reads only: no moving, no saving."""

    def __init__(self, path: str = STATE_PATH, readonly: bool = False) -> None:
        self.path = path
        self.readonly = readonly
        self.read_only = readonly      # True after an unreadable file, or for readonly
        self.problem = ""
        self._doc: dict | None = None
        self._dirty_at = 0.0           # when the first unsaved change came (the writer's)
        self._wake = None
        self._writer_on = False
        self._flush_lock = threading.Lock()
        self._enc: dict = {}           # account id -> (id(state), rev, its JSON text): _dumps_cached
        self._enc_full_at = 0.0        # when the last full encode was (ENC_FULL_EVERY)

    def _set_aside(self, path: str) -> None:
        if self.readonly:
            return
        try:
            os.replace(path, f"{path}.bad-{int(time.time())}")
        except OSError:
            pass

    def _read(self) -> dict:
        unreadable = False
        for path in (self.path, self.path + ".bak"):
            try:
                with open(path, encoding="utf-8") as fh:
                    doc = json.load(fh)
            except FileNotFoundError:
                continue
            except (OSError, ValueError) as exc:
                doc, why = None, f"{os.path.basename(path)}: {type(exc).__name__}"
            else:
                why = f"{os.path.basename(path)}: not a progress file"
            if isinstance(doc, dict) and isinstance(doc.get("accounts", {}), dict):
                if unreadable and not self.readonly:
                    print(f"The players' progress ({self.problem}) could not be read: the backup copy is used. The damaged file "
                          f"is kept beside it (.bad-...).", file=sys.stderr, flush=True)
                return doc
            unreadable = True
            self.problem = why
            self._set_aside(path)
        if unreadable:
            self.read_only = True
            if not self.readonly:
                print(f"The players' progress ({self.problem}) could not be read, and there is no good backup copy. NOTHING IS SAVED "
                      f"until you stop the server, put a good copy at {self.path} and start it again. The damaged file is kept "
                      f"beside it (.bad-...).", file=sys.stderr, flush=True)
        return {"v": 1, "accounts": {}}

    def _load(self) -> dict:
        if self._doc is None:
            self._doc = self._read()
            if (not self.readonly and not self.read_only and self.path == STATE_PATH
                    and self._doc.get("season") != FRESH_START):
                self._fresh_start()
        return self._doc

    def _fresh_start(self) -> None:
        """Oct 25 plan: when the voted system goes live everyone starts
        again, so nobody keeps a head start from the stand-in one. Once per
        FRESH_START, on the main server: the old file is kept whole next to
        this one (progress-before-<FRESH_START>.json), then every account
        gets a new state. Its "rev" keeps counting up, so a regional
        server's copy is never taken for the newer one."""
        doc = self._doc
        backup = os.path.join(os.path.dirname(self.path), f"progress-before-{FRESH_START}.json")
        try:
            if not os.path.exists(backup):
                tmp = backup + ".tmp"
                with open(tmp, "w", encoding="utf-8") as fh:
                    fh.write(json.dumps(doc, separators=(",", ":")))   # dumps: the C encoder (json.dump: ~6x slower)
                    fh.flush()
                    os.fsync(fh.fileno())
                os.replace(tmp, backup)
        except OSError:
            return          # no backup, no reset: try again on the next start
        accounts = doc.setdefault("accounts", {})
        for aid, old in list(accounts.items()):
            st = new_state()
            st["rev"] = int((old or {}).get("rev", 0) or 0) + 1
            accounts[aid] = st
        doc["season"] = FRESH_START
        try:
            self.save()
        except OSError:
            pass

    def save(self) -> None:
        doc = self._load()
        if self.read_only:
            raise OSError(f"progress store is read-only ({self.problem or 'readonly'})")
        if self._writer_on:
            # Nov 9 evening: the main server's saves go to one writer
            # thread (start_writer): the change is in memory now, on disk
            # within SAVE_DELAY, the changes of that time in one write.
            if not self._dirty_at:
                self._dirty_at = time.monotonic()
            self._wake.set()
            return
        self._write_text(json.dumps(doc, separators=(",", ":")))

    def start_writer(self) -> None:
        """Saves from now on in the background (the main server: run_server).
        Each one took ~80 ms (the whole 3.2 MB file, fsync) with the lock held,
        inside every region's POST /progress."""
        if self._writer_on or self.readonly:
            return
        self._wake = threading.Event()
        self._writer_on = True
        threading.Thread(target=self._writer, name="progress-writer", daemon=True).start()

    def stop_writer(self) -> None:
        """Back to saving at once, after writing what's waiting (a hot reload)."""
        self._writer_on = False
        if self._wake is not None:
            self._wake.set()
        self.flush()

    def _writer(self) -> None:
        wake = self._wake
        while self._writer_on and wake is self._wake:
            wake.wait(30.0)
            if not self._writer_on or not self._dirty_at:
                if not self._dirty_at:
                    wake.clear()
                continue
            wait = SAVE_DELAY - (time.monotonic() - self._dirty_at)
            if wait > 0:
                time.sleep(wait)
            if not self.flush():
                time.sleep(SAVE_DELAY)          # a failed write: again soon, the changes kept in memory

    def flush(self) -> bool:
        """Write the waiting changes now (the writer, shutdown, a hot reload).
        False when the write failed (they stay waiting)."""
        with self._flush_lock:
            with _lock:
                if not self._dirty_at or self._doc is None:
                    if self._wake is not None:
                        self._wake.clear()
                    return True
                if self._wake is not None:
                    self._wake.clear()
                text = self._dumps_cached(self._doc)
                since = self._dirty_at
                self._dirty_at = 0.0
            try:
                self._write_text(text)
                return True
            except Exception as exc:
                with _lock:
                    if not self._dirty_at:
                        self._dirty_at = since
                    if self._wake is not None:
                        self._wake.set()          # the writer tries again (after SAVE_DELAY)
                hook = ON_SAVE_ERROR
                if hook is not None:
                    try:
                        hook(exc)
                    except Exception:
                        pass
                return False

    def _dumps_cached(self, doc: dict, now: float | None = None) -> str:
        """The whole file's text, as json.dumps(doc) gives it, with each
        account's own text kept from the last save while that account's state
        is the same object with the same "rev" (every change goes through
        update: a new copy, rev + 1). Only the changed accounts are encoded
        again; the rest is joining strings. Every ENC_FULL_EVERY seconds all of
        it is encoded again anyway (a change made some other way is never
        lost for longer). Nov 17 (the owner): the main server's background writer encoded the whole
        4.8 MB file on every save, ~65 ms of the one Python thread that runs
        at a time, within a second of any change; at the North America peak
 1,293 hits took 85 ms (median) to 341 ms to answer.
        ENC_CACHE False: the plain json.dumps, as before."""
        now = time.monotonic() if now is None else now
        accounts = doc.get("accounts")
        if not ENC_CACHE or not isinstance(accounts, dict):
            return json.dumps(doc, separators=(",", ":"))
        if not isinstance(getattr(self, "_enc", None), dict):
            self._enc, self._enc_full_at = {}, 0.0
        full = now - self._enc_full_at >= ENC_FULL_EVERY
        if full:
            self._enc = {}
            self._enc_full_at = now
        enc = self._enc
        parts = []
        for key, st in accounts.items():
            hit = enc.get(key)
            rev = st.get("rev") if isinstance(st, dict) else None
            if hit is not None and hit[0] == id(st) and hit[1] == rev:
                text = hit[2]
            else:
                text = json.dumps(st, separators=(",", ":"))
                enc[key] = (id(st), rev, text)
            parts.append(json.dumps(str(key)) + ":" + text)
        if len(enc) > len(accounts):
            for key in [k for k in enc if k not in accounts]:
                enc.pop(key, None)
        head = '"accounts":{' + ",".join(parts) + "}"
        rest = [json.dumps(str(k)) + ":" + json.dumps(v, separators=(",", ":"))
                for k, v in doc.items() if k != "accounts"]
        return "{" + ",".join([head] + rest) + "}"

    def _write_text(self, text: str) -> None:
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        tmp = self.path + ".tmp"
        t0 = time.perf_counter()
        # Nov 9: json.dump to a file runs the pure-Python encoder;
        # dumps runs the C one, ~6x faster, the same text.
        with open(tmp, "w", encoding="utf-8") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        if os.path.exists(self.path):
            os.replace(self.path, self.path + ".bak")
        os.replace(tmp, self.path)
        ms = (time.perf_counter() - t0) * 1000.0
        hook = ON_SLOW_SAVE
        if hook is not None and ms >= SLOW_SAVE_MS:
            try:
                hook(ms, len(text))
            except Exception:
                pass

    def get(self, account_id: int, create: bool = True) -> dict | None:
        accs = self._load().setdefault("accounts", {})
        st = accs.get(str(account_id))
        if st is None and create:
            st = new_state()
            accs[str(account_id)] = st
        if st is not None and st.get("aid") != int(account_id):
            st["aid"] = int(account_id)      # whose state it is (everything_unlocked)
        return st

    def put(self, account_id: int, st: dict) -> None:
        self._load().setdefault("accounts", {})[str(account_id)] = st


SLOW_SAVE_MS = 50.0
ENC_CACHE = True             # Store._dumps_cached: re-encode only the accounts that changed
ENC_FULL_EVERY = 900.0       # s: and everything again this often
ON_SLOW_SAVE = None          # (ms, bytes) for a save that took SLOW_SAVE_MS or more (login_flow logs it)
SAVE_DELAY = 1.0             # the background writer: a change is on disk within this (start_writer)
ON_ITEM_SWAP = None          # (account, {"old", "new", "chips"}) an old skin swapped for good (login_flow logs it)
ON_SAVE_ERROR = None         # (exception) when the background writer couldn't write (login_flow logs it)
_OLD_STORE = globals().get("STORE")
STORE = Store()
_old_writer = bool(getattr(_OLD_STORE, "_writer_on", False))
if _old_writer:
    # a hot reload: the old store's writer finishes, the new one carries on
    try:
        _OLD_STORE.stop_writer()
    except Exception:
        pass
if _OLD_STORE is not None and getattr(_OLD_STORE, "path", None) == STORE.path:
    # a hot reload: the same accounts in memory (a save from code running
    # on either side of the reload writes the same doc)
    STORE._doc = getattr(_OLD_STORE, "_doc", None)
    STORE.read_only = getattr(_OLD_STORE, "read_only", False)
    STORE.problem = getattr(_OLD_STORE, "problem", "")
    if _old_writer:
        STORE.start_writer()
del _OLD_STORE, _old_writer


# default_item.xml's 7-day rows (maintenance_type period, 604,800 s): Armor-Piercing and Soft-Point Bullet, Sticky
# Grenade, Claymore, Shock Grenade, Decoy Grenade. The starter list (progression_data "starter") has their items, for
# good; new_state makes them rentals with "timed_items" on.
STARTER_TIMED_GOODS = (31022002, 31032002, 50022002, 50052002, 50072002, 50142002)


def new_state(now: float | None = None) -> dict:
    s = settings()
    d = data()
    owned = sorted({i for i in d.get("starter", []) if i not in d.get("_skin_gun", {})})
    st = {"v": 1, "xp": 0, "gp": int(s["start_gp"]), "chips": 0, "owned": owned,
          "paid_level": 1, "created": int(now or time.time()),
          "daily": {"day": "", "ids": [], "count": {}, "done": []},
          "challenges": {"count": {}, "done": []},
          "custom": {}, "weapons": {}, "storage": [], "storage_seq": 0, "log": []}
    if int(s.get("loadout_slots") or 10) < 10:
        st["loadouts"] = max(1, int(s["loadout_slots"]))        # (open_loadouts; without it an account has all ten)
    if _match_settings().get("game_loadouts") is True:
        st["ready_loadouts"] = 1                                 # (login_flow.fill_game_loadouts)
    if s.get("level1_at_start"):
        for goods in (d.get("_level_rewards") or {}).get(1, []) or []:
            to_storage(st, int(goods), SOURCE_LEVEL, now)
    if timed_on():
        # (Dec 18) default_item.xml starts an account with six 7-day goods
        # STARTER_TIMED_GOODS: with "timed_items" on (the original copy) they are rentals for their week, as the
        # game gave them, not the starter guns for good. The two bullets too, with "bullets_free" 0.
        for goods in STARTER_TIMED_GOODS:
            tg = timed_goods(goods)
            if tg is None or tg[0] in _for_good_items():
                continue
            if tg[0] in st["owned"]:
                st["owned"].remove(tg[0])
            grant_timed(st, goods, now)
    return st


def _log(st: dict, text: str) -> None:
    st.setdefault("log", []).append([int(time.time()), text])
    del st["log"][:-int(settings()["log_keep"])]


# ---------------------------------------------------------------- owning things
SKIN_UNLOCK_CHALLENGE = 6     # item_list.xml unlock_type: unlock_index = a challenge
SKIN_UNLOCK_WEAPON_LEVEL = 7  # unlock_index = the gun's weapon level
# Our own kind (never in the game's item_list): the Diamond (tools/
# revival_diamond.py; the owner's pick, Nov 8): unlock_index = the weapon class
# (progression_data weapons' category); it comes once every gun of that class
# that has a Gold skin has its Gold challenge done.
SKIN_UNLOCK_CLASS_GOLD = 101    # the game's own unlock types stop at 14 (9 is a box unlock)
# Our second kind: Deep Space (tools/revival_deepspace.py; Nov 10, the owner): every class's Diamond is the player's
# (class_gold_done for each class of progression_data "revival_diamond").
SKIN_UNLOCK_ALL_DIAMOND = 102
EARNED_SKIN_KINDS = (SKIN_UNLOCK_CHALLENGE, SKIN_UNLOCK_WEAPON_LEVEL, SKIN_UNLOCK_CLASS_GOLD,
                     SKIN_UNLOCK_ALL_DIAMOND)

# Oct 27, the owner's report. The five
# bullets (item_list itemslot 7): Common, Armor-Piercing, Soft-Point, EMP and
# Magnum. Before, AP / Soft-Point came with the account and EMP / Magnum with
# a gun's first weapon level, and the store sold EMP and Magnum only as
# rentals, which this server doesn't sell (Oct 27).
# Oct 28, the owner's report: the Common Bullet (3101) is nobody's any more (it fires the same as
# None, which every gun has); a gun that had it on gets None.
FREE_BULLETS = frozenset({3102, 3103, 3105, 3106})


def free_bullets() -> frozenset:
    """The bullets every account has for good: all four, or none with "bullets_free" 0 (then they are rented)."""
    s = settings()
    return FREE_BULLETS if s.get("bullets_free", 1) or not s.get("timed_items") else frozenset()


def owned_raw(st: dict) -> set:
    """What the account's own lists hold for good. The starter's two bullets, for good in an account made before
    "bullets_free" 0, aren't among them then (login_day makes them the week's rentals the game gave)."""
    owned = set(st.get("owned", []))
    return (owned if free_bullets() else owned - FREE_BULLETS) | set(st.get("bought", []))


# Nov 10 (a player): the "Naked Character" top 15110 and the icon-less emotes
# 10511-10513 (login_flow.NOBODYS_GEAR) neither.
NOBODYS_ITEMS = frozenset({3101, 15110, 10511, 10512, 10513})
# Oct 27, the owner's report. Officially it was only
# ever rented, and every one of its store listings is hidden in this client's
# shop_info.xml, so nobody could get it: everyone has it, like the frag and
# the flash.
# Nov 12 (a player;
# the owner: everyone): the Health Grenade 5233 (gun 233), in every inventory
# while every gun was free and gone with the guns on Oct 26. Officially only
# a map pickup (no store listing, collection_type 0); the heal is the
# server's (bots.heal_tick).
FREE_WEAPONS = frozenset({5011, 5233})
# Nov 1, a player, the game said "The sales season of the item is finished".
# Both Killcount Charms are package items (attachments "earned"), so nobody
# had one. the owner: free for everyone; they only show a gun's kill count.
FREE_CHARMS = frozenset({32150, 32977})
# The Galaxy skins' own attachments (Nov 15, the owner; their pick: they come with the skins). The Galaxy weapon skins
# are in the Chip Shop, but the Galaxy Silencer .338 (32822) and the Galaxy
# pistol Silencer (32952) and Tactical Laser (32953) were only in the Galaxy
# SR / Pistol Selection Coupon packages (shop_info is_sell false, attachments
# "earned"), so nobody could have one. A Galaxy sniper skin brings the .338
# silencer, a Galaxy pistol skin the pistol silencer and laser, bought before
# or after this.
GALAXY_SR_SKINS = frozenset({32812, 32813, 32814, 32815, 32816, 32817, 32818, 32819, 32820, 33095})
GALAXY_PISTOL_SKINS = frozenset({32942, 32943, 32944, 32945, 32946, 32947, 32948, 32949, 32950, 32951, 32954,
                                 33212, 33213})
GALAXY_SR_PARTS = frozenset({32822})
GALAXY_PISTOL_PARTS = frozenset({32952, 32953})


def galaxy_parts(items: set) -> set:
    """The Galaxy attachments that come with the Galaxy skins in items."""
    out = set()
    if items & GALAXY_SR_SKINS:
        out |= GALAXY_SR_PARTS
    if items & GALAXY_PISTOL_SKINS:
        out |= GALAXY_PISTOL_PARTS
    return out
# Items taken out of the game, and what their owners have instead (Nov 10,
# the owner, a player's report). The Karambit
# 21244 "Rose gold" (Season 1 pass step 55; collection_type 0, never in a
# store) wears camo 135, rosegold.dds, the same finish as the Rose Gold
# Karambit 30660 (camo 129), but the game's icon for it has roses on the
# blade. Whoever got it (the pass, a test account) has 30660 instead, and the
# pass step pays 30660 (a newer launcher shows that step's knife with
# 30660's icon, revival_i).
RETIRED_ITEMS = {21244: 30660}
# (Dec 23, the owner) it is back: the next launcher gives it the rose blade the game has a finished model for
# (claw_knife_1_rose) and the store sells it for its own 80,000 GP. match_settings "karambit_21244" (off = as above),
# on together with that launcher. Whoever had 30660 in its place has both from then on (item_swaps).
KARAMBIT = 21244
# Skins that left the game because their own look was never in it, and the finished one their owners get instead (Dec
# 23): the City CF-X50 30164 was the Metal Blood model, so Metal Blood 30059; the "Working.." PSG-1 30169 plain
# Woodland, so Kawaii Killer 30680. Once per account, for good and logged; an owner who has the new one already gets
# SKIN_SWAP_CHIPS chips. match_settings "skin_swaps" (off = owners keep the old ones).
SKIN_SWAPS = {30164: 30059, 30169: 30680}
SKIN_SWAP_CHIPS = 25          # what the Vault Case cost them


def retired_items() -> dict:
    """{item taken out of the game: what its owners have instead}, by this server's settings."""
    ms = _match_settings()
    out = {} if ms.get("karambit_21244") is True else dict(RETIRED_ITEMS)
    if ms.get("skin_swaps") is True:
        out.update(SKIN_SWAPS)
    return out


def _item_swaps_due(st: dict) -> list:
    """The old items this account still has to be paid for (item_swaps)."""
    ms = _match_settings()
    olds = (list(SKIN_SWAPS) if ms.get("skin_swaps") is True else []) + \
        ([KARAMBIT] if ms.get("karambit_21244") is True else [])
    if not olds:
        return []
    done = st.get("item_swaps") or {}
    have = set(st.get("owned") or ()) | set(st.get("bought") or ())
    return [i for i in olds if i in have and str(i) not in done]


def item_swaps(st: dict) -> list:
    """Pay this account's swaps not done yet: [{"old", "new", "chips"}]. The new item (or the chips) goes in first, then
    the old one goes; update() keeps all of it or nothing. The Karambit isn't taken: its owner gets 30660 beside it."""
    out = []
    for old in _item_swaps_due(st):
        new, chips = SKIN_SWAPS.get(old) or RETIRED_ITEMS[old], 0
        if old == KARAMBIT:
            if new not in st["owned"]:
                st["owned"].append(new)
        else:
            rest = dict(st, **{k: [i for i in st.get(k) or [] if i != old] for k in ("owned", "bought")})
            if new in owned_items(rest):
                chips = SKIN_SWAP_CHIPS
                st["chips"] = int(st.get("chips", 0)) + chips
            else:
                st.setdefault("owned", []).append(new)
            for k in ("owned", "bought"):
                if old in (st.get(k) or ()):
                    st[k] = [i for i in st[k] if i != old]
        st.setdefault("item_swaps", {})[str(old)] = [int(time.time()), new, chips]
        _log(st, f"item {old} " + ("back, 30660 kept" if old == KARAMBIT else
                                    f"left the game: {chips} chips, has {new}" if chips else f"left the game: {new} for it"))
        out.append({"old": old, "new": new, "chips": chips})
    return out


def _karambit_new(st: dict) -> None:
    """A Karambit 21244 got from now on is just that: no 30660 with it."""
    if _match_settings().get("karambit_21244") is True and KARAMBIT in (st.get("owned") or ()):
        st.setdefault("item_swaps", {}).setdefault(str(KARAMBIT), [int(time.time()), 0, 0])


HOLOGRAPHIC_LEVEL = 50


def level_skins() -> frozenset:
    return frozenset()


def collection_rewards() -> frozenset:
    """The skins the Collection screen gives for three others (not the ones whose own part it gives for having them)."""
    return frozenset(int(r[0]) for r in (data().get("collection") or {}).values()
                     if int(r[0]) not in {int(c) for c in r[1]})


def out_of_boxes() -> frozenset:
    """Items no box gives here: the Holographic skins that come with a level, and with match_settings
    "collection_rewards_in_boxes": false (Dec 23, Revival) the Collection's rewards."""
    out = level_skins()
    return out | collection_rewards() if _match_settings().get("collection_rewards_in_boxes") is False else out


def box_rows_out(table: list) -> list:
    """A box's draw rows without those (out_of_boxes). The rows that weighed the same share theirs, so a tier of the
    Revival Crate or the Vault Case comes as often as before."""
    gone = out_of_boxes()
    if not gone or not any(r[3] == "item" and int(r[4]) in gone for r in table):
        return table
    left = [r for r in table if not (r[3] == "item" and int(r[4]) in gone)]
    was, now = {}, {}
    for rows, sums in ((table, was), (left, now)):
        for r in rows:
            sums[r[1]] = sums.get(r[1], 0) + 1
    return [[r[0], round(float(r[1]) * was[r[1]] / now[r[1]], 3), *r[2:]] if was[r[1]] != now[r[1]] else r for r in left]


def skin_unlocked(st: dict, gun: int, skin: list, rare: int | None = None) -> bool:
    """Does an owned gun's skin come with it? [item, grade, unlock_type,
    unlock_index]: a challenge to finish (Gold), a weapon level to reach
    (Nebula), else every skin below the rare grade."""
    grade = skin[1] if len(skin) > 1 else 0
    kind = skin[2] if len(skin) > 2 else 0
    index = skin[3] if len(skin) > 3 else 0
    if kind == SKIN_UNLOCK_CHALLENGE:
        return index in set(st.get("challenges", {}).get("done", []))
    if kind == SKIN_UNLOCK_WEAPON_LEVEL:
        return weapon_level(st, gun) >= index
    if kind == SKIN_UNLOCK_CLASS_GOLD:
        return class_gold_done(st, index)
    if kind == SKIN_UNLOCK_ALL_DIAMOND:
        return all_diamonds_done(st)
    return grade < (int(settings()["rare_grade"]) if rare is None else rare)


_CLASS_GOLD: dict = {}


def class_gold_challenges(cls: int) -> list:
    """Per gun of a weapon class that has a Gold skin: its Gold challenge(s)
    (progression_data "revival_diamond" "gold": {class: [[challenge], ...]},
    from the Gold items of item_list.xml, tools/patch_revival_diamond.py)."""
    d = data()
    if _CLASS_GOLD.get("doc") is not d:
        gold = (d.get("revival_diamond") or {}).get("gold") or {}
        _CLASS_GOLD.clear()
        _CLASS_GOLD.update(doc=d, by={int(k): [[int(c) for c in g] for g in v] for k, v in gold.items()})
    return _CLASS_GOLD["by"].get(int(cls), [])


def class_gold_done(st: dict, cls: int) -> bool:
    """Every gun of the class with a Gold skin has its Gold."""
    guns = class_gold_challenges(cls)
    done = set(st.get("challenges", {}).get("done", []))
    return bool(guns) and all(any(c in done for c in golds) for golds in guns)


def all_diamonds_done(st: dict) -> bool:
    """Every class that has a Diamond has it (Deep Space's rule)."""
    classes = ((data().get("revival_diamond") or {}).get("by_class") or {}).keys()
    return bool(classes) and all(class_gold_done(st, int(c)) for c in classes)


def unlock_everyone() -> bool:
    """"unlock_all_accounts": "all": everybody on this server owns everything (Dec 27, asked for by people who run their own
    servers). Never what the game hides or never finished: login_flow.locked_for."""
    return settings().get("unlock_all_accounts") == "all"


def everything_unlocked(st) -> bool:
    """A test account that owns everything (settings "unlock_all_accounts")."""
    if unlock_everyone():
        return isinstance(st, dict)
    try:
        aid = st.get("aid") if isinstance(st, dict) else None
        return aid is not None and int(aid) in set(settings().get("unlock_all_accounts") or [])
    except (TypeError, ValueError):
        return False


# What the store lists and our tables leave out, and the gear a new account starts with (tools/original_goods.py).
ORIGINAL_GOODS_PATH = os.path.join(HERE, "original_goods.json")
_ORIGINAL_GOODS: list = [None]


def original_goods() -> dict:
    if _ORIGINAL_GOODS[0] is None:
        try:
            with open(ORIGINAL_GOODS_PATH, encoding="utf-8") as fh:
                doc = json.load(fh)
        except (OSError, ValueError):
            doc = {}
        _ORIGINAL_GOODS[0] = doc if isinstance(doc, dict) else {}
    return _ORIGINAL_GOODS[0]


def free_gear() -> set:
    """The items every inventory has whatever its progress: all gear and the Killcount Charms (FREE_CHARMS), or with
    "gear_free" 0 the game's own start (the charms are 300 CHIPs each there)."""
    start = original_goods().get("start") if not settings().get("gear_free", 1) else None
    return (set(start) if start else set(data().get("free_items", [])) | FREE_CHARMS) - box_only_items()


def outfit_package(goods) -> list:
    """What a pass's outfit package (step 3 of passes 5-16) holds, with "gear_free" 0; else []."""
    if settings().get("gear_free", 1):
        return []
    return (original_goods().get("packages") or {}).get(str(int(goods))) or []


def owned_for_good(st: dict) -> set:
    """owned_items without the rentals running now: one of them can still be bought for good (Dec 23: a rented skin or
    emote was "already purchased", and a rented gun bought for good stood under Timed until the next login)."""
    return owned_items({**st, "timed": {}}) if st.get("timed") and timed_on() else owned_items(st)


def original_listing(goods):
    """(item, seconds or None) of a store listing that only "rentals_sold" sells, else None. The time is None for goods
    kept for good."""
    if not settings().get("rentals_sold"):
        return None
    try:
        g = str(int(goods))
    except (TypeError, ValueError):
        return None
    row = (original_goods().get("rentals") or {}).get(g)
    if row:
        return (int(row[0]), int(row[1])) if timed_on() else None
    item = (original_goods().get("sold") or {}).get(g)
    return (int(item), None) if item is not None else None


def buy_listing(st: dict, goods: int, now: float | None = None) -> tuple[bool, str, list]:
    """Buy one of those: (ok, reason, item indexes that are new or run longer)."""
    row = original_listing(goods)
    if row is None or row[0] in retired_items():
        return False, "not for sale", []
    item, seconds = row
    purse = "gp" if game_price(goods, "gp") is not None else "chips"
    price = game_price(goods, purse)
    if price is None:
        return False, "not for sale", []
    if item in owned_for_good(st):
        return False, "owned", []
    if int(st.get(purse, 0)) < price:
        return False, purse, []
    st[purse] = int(st.get(purse, 0)) - price
    if seconds is not None:
        grant_timed(st, goods, now)
    else:
        st.setdefault("owned", []).append(item)
        st.setdefault("bought", []).append(item)
    _log(st, f"bought {goods} (item {item}{'' if seconds is None else f', {seconds // 86400} d'}) for {price} "
             f"{'GP' if purse == 'gp' else 'chips'}")
    return True, "", [item]


def owned_items(st: dict) -> set:
    """Item indexes the player has: what they own plus the skins that come
    with an owned gun (skin_unlocked)."""
    d = data()
    if everything_unlocked(st):
        return retired_swapped({int(i) for i in d.get("positions", {})} | FREE_BULLETS | FREE_WEAPONS
                               | FREE_CHARMS)   # test accounts: everything
    s = settings()
    rare = int(s["rare_grade"])
    # the starter list (default_item.xml) holds attachments too: those come
    # by weapon level (attachment_items), not with the account
    out = set(st.get("owned", [])) - d.get("_starter_attachments", set())
    if s.get("all_guns"):
        out |= {w["base"] for w in d.get("weapons", {}).values()}
    # gear, characters, emotes: every inventory has them (the lobby sends
    # them whatever the guns setting), so the store and boxes count them
    out |= free_gear() | free_bullets() | FREE_WEAPONS
    if not s.get("gear_free", 1):
        # (Dec 23) the game's start has 29 plain attachments in the inventory: the Equipment page shows one a gun's
        # level doesn't reach yet as "Weapon Level 13 required" (0x1401a7810), and one that isn't there as not owned.
        # attachment_allowed still asks for the level.
        out |= d.get("_starter_attachments", set()) - (FREE_BULLETS - free_bullets())       # (two of them bullets, for a week)
    if s.get("timed_items"):
        out |= timed_active(st)              # rentals until their end (Dec 17)
    # skins are earned unless free_skins, whether or not every gun is owned
    # (Oct 26: guns bought again, skins still earned as voted; before, with
    # all_guns off, an owned gun brought its common skins)
    earned_only = not s.get("free_skins")
    # a gun held only through one of its skins counts as held (Nov 8, a player
    # Honey Badger Mastery V done, 1,000 kills with their Honey
    # Badger skins, no Gold Honey Badger: the plain gun wasn't theirs, so its
    # Gold and Nebula skins never came; the owner d57: to a player both are "a
    # VSS")
    held = out | skin_gun_bases(out)
    by_level = level_skins()
    for gid, w in d.get("weapons", {}).items():
        if w["base"] in held:
            out.update(sk[0] for sk in w.get("skins", [])
                       if (not earned_only or (len(sk) > 2 and sk[2] in EARNED_SKIN_KINDS))
                       and skin_unlocked(st, int(gid), sk, rare))
            if by_level and weapon_level(st, int(gid)) >= HOLOGRAPHIC_LEVEL:
                out.update(by_level.intersection(sk[0] for sk in w.get("skins", [])))
    out |= attachment_items(st)
    out |= community_camos_by("free")
    out |= set(st.get("bought", []))       # shop items, even a starter attachment's skin
    out |= galaxy_parts(out)
    return retired_swapped(out - unearned_custom(st, out) - NOBODYS_ITEMS)


def community_camos_by(_how: str) -> set:
    return set()


def community_crate(table: list) -> list:
    return table


def retired_swapped(items: set) -> set:
    """items with each retired item (retired_items) replaced by what its
    owners have instead."""
    retired = retired_items()
    if not retired or not items.intersection(retired):
        return items
    out = set(items)
    for old, new in retired.items():
        if old in out:
            out.discard(old)
            if new:
                out.add(new)
    return out


def unearned_custom(st: dict, have=None) -> set:
    """Emblems, titles and dog tags the player has only because the game's
    starter list (default_item.xml) names them: the 383 challenge ones
    ("Earned when [K2C Mastery III] is achieved"). They are the player's once
    one of the challenges that pays them is done (Oct 27, the owner). The
    Trainee emblem, the Iron Sight title and the Basic Dog Tag stay free."""
    d = data()
    starter = d.get("_custom_starter") or set()
    if not starter:
        return set()
    done = set(st.get("challenges", {}).get("done", []))
    earn = d.get("_custom_earn") or {}
    have = starter if have is None else (set(have) & starter)
    return {i for i in have if not (earn.get(i, set()) & done)}


def attachment_items(st: dict) -> set:
    """The attachments the player has: whole families (a scope and all its
    skins) that an owned gun's weapon level has reached (item_level_info:
    the K2C's level 1 gives the holographic sight, level 5 the ACOG...),
    plus the families no gun's levels give (charms, flags, silencer...).
    One with a challenge rule (item_list unlock 6) needs that challenge."""
    d = data()
    att = d.get("attachments") or {}
    if settings().get("all_guns"):
        return {int(i) for i in (att.get("family") or {})}     # every attachment, from day one
    gated = d.get("_gated_families", set())
    owned = set(st.get("owned", [])) | set(st.get("bought", [])) | FREE_WEAPONS
    if timed_on():
        owned |= timed_active(st)       # (Dec 23) a rented gun takes the attachments its level has, as a bought one
    unlocked = set()
    for gid, w in d.get("weapons", {}).items():
        wl = d.get("weapon_levels", {}).get(gid)
        # The gun or any skin of it (a skin is a whole gun in the game): Oct
        # 28, a player had a camo Kar98k and not the plain one, so its
        # levels gave nothing, not even the Kar98k ZF scope of level 1; the
        # game offered the scope for sale, and the shop said "not for sale".
        if not wl or (w["base"] not in owned
                      and not any(sk[0] in owned for sk in w.get("skins", []))):
            continue
        lv = weapon_level(st, int(gid))
        unlocked.update(int(f) for f, need in (wl.get("families") or {}).items() if lv >= int(need))
    done = set(st.get("challenges", {}).get("done", []))
    chal = att.get("challenge", {})
    # ranked and event rewards, package and battle pass skins: only once
    # earned or bought (owned_items takes those from st), never with the
    # family (Oct 27: a battle pass Ultramarine Quick Shot usable)
    earned = data().get("_earned_attachments") or set()
    # with "gear_free" 0 what the store sells is bought (or won): charms, reticles, a sight's camos
    sold = set() if settings().get("gear_free", 1) else set(original_goods().get("bought_parts") or ())
    if not free_bullets():
        sold |= FREE_BULLETS
    out = set()
    for item, fam in (att.get("family") or {}).items():
        if fam in gated and fam not in unlocked:
            continue
        need = chal.get(item)
        if need and need not in done:
            continue
        if int(item) in earned or (int(item) in sold and not need):
            continue
        out.add(int(item))
    return out


# ---------------------------------------------------------------- weapon levels
def weapon_exp(st: dict, gun: int) -> int:
    return int((st.get("weapons") or {}).get(str(gun), 0))


def weapon_level_for(gun: int, exp: int) -> int:
    """1 to 100: the first level whose end (target_exp) is above exp."""
    targets = (data().get("weapon_levels", {}).get(str(gun)) or {}).get("targets") or []
    for lv, target in enumerate(targets, 1):
        if target < 0 or exp < target:
            return lv
    return max(1, len(targets))


def shown_weapon(gun: int, exp: int) -> tuple[int, int]:
    """(exp, level) of a gun as the game is told: the real ones, or with
    all_guns and show_max_weapon_level, one below the top level (its exp at
    least that level's start). Attachments unlock by level 40 at the most
    (item_level_info.xml), so the game locks none; the Nebula skin wants
    level 100 (item_list unlock_type 7), so the game still shows it locked
    until the gun really gets there. Shown the top level, the game offered
    Nebula skins the server then refused to equip. With everybody unlocked
    ("unlock_all_accounts": "all") the top level itself: every part and skin is theirs,
    and the game would hold them back at a gun's real level ("Weapon Level 23 required")."""
    s = settings()
    if unlock_everyone():
        targets = (data().get("weapon_levels", {}).get(str(gun)) or {}).get("targets") or []
        start = targets[-2] if len(targets) >= 2 and targets[-2] > 0 else 0
        return max(int(exp), start), max(100, len(targets))
    if s.get("all_guns") and s.get("show_max_weapon_level"):
        targets = (data().get("weapon_levels", {}).get(str(gun)) or {}).get("targets") or []
        if not targets:
            return int(exp), 100
        real = weapon_level_for(gun, exp)
        if real >= len(targets):
            return int(exp), real
        show = max(1, len(targets) - 1)
        start = targets[show - 2] if show >= 2 and targets[show - 2] > 0 else 0
        return max(int(exp), start), show
    return int(exp), weapon_level_for(gun, exp)


def weapon_level(st: dict, gun: int) -> int:
    return weapon_level_for(gun, weapon_exp(st, gun))


def add_weapon_exp(st: dict, gun: int, exp: int) -> tuple[int, int]:
    """Returns (level before, level after)."""
    before = weapon_level(st, gun)
    w = st.setdefault("weapons", {})
    w[str(gun)] = min(2**31 - 1, weapon_exp(st, gun) + max(0, int(exp)))
    return before, weapon_level(st, gun)


def attachment_level(gun: int, item: int):
    """The weapon level at which a gun's levels give this attachment's family
    (the attachment and its skins), or None when its levels don't give it
    (no level needed on this gun)."""
    fam = ((data().get("attachments") or {}).get("family") or {}).get(str(item))
    if fam is None:
        return None
    lv = ((data().get("weapon_levels", {}).get(str(gun)) or {}).get("families") or {}).get(str(fam))
    return int(lv) if lv is not None else None


def attachment_skin(item: int) -> bool:
    """A skin of an attachment (the Cartoon Holographic Sight, a box's ACOG
    skin...), not the plain one a gun's weapon level gives (the Holographic
    Sight itself)."""
    d = data()
    fam = (d.get("attachments") or {}).get("family") or {}
    return str(int(item)) in fam and int(item) not in (d.get("_level_given") or set())


def attachment_allowed(st: dict, gun: int, item: int) -> bool:
    if settings().get("all_guns") or everything_unlocked(st):
        return True
    if item in set(st.get("bought", [])) or item in FREE_BULLETS:
        return True          # bought in the shop (or a bullet): usable at once
    # Oct 28, the owner's report: a skin the player has (a box,
    # a pass, a reward, its family) goes on any gun it fits, at any weapon
    # level. The plain attachment still waits for the gun's level.
    if settings().get("skins_any_level") and attachment_skin(item):
        return True
    need = attachment_level(gun, item)
    return need is None or weapon_level(st, gun) >= need


def owns_gun(st: dict, gun: int) -> bool:
    w = data().get("weapons", {}).get(str(gun))
    if w and (settings().get("all_guns") or everything_unlocked(st)):
        return True
    return bool(w) and (w["base"] in set(st.get("owned", [])) or w["base"] in FREE_WEAPONS)


def gun_for_goods(goods: int):
    return data().get("_goods_gun", {}).get(int(goods))


def price_of(goods: int):
    gid = gun_for_goods(goods)
    if gid is None:
        return None
    return data()["weapons"][str(gid)].get("price")


def buy(st: dict, goods: int) -> tuple[bool, str, list]:
    """Buy a gun (its shop goods) with GP. Returns (ok, reason, new item
    indexes): the gun and the skins that come with it."""
    gid = gun_for_goods(goods)
    if gid is None:
        return _buy_shop_item(st, goods)
    w = data()["weapons"][str(gid)]
    if w["base"] in set(st.get("owned", [])) or settings().get("all_guns"):
        return False, "owned", []
    price = int(w.get("price") or 0)
    if st.get("gp", 0) < price:
        return False, "gp", []
    before = owned_for_good(st)
    st["gp"] = int(st.get("gp", 0)) - price
    st.setdefault("owned", []).append(w["base"])
    _log(st, f"bought {w['name']} for {price} GP")
    return True, "", sorted(owned_for_good(st) - before)


def name_change(st: dict, price: int, cooldown_s: int, now: float | None = None) -> tuple[bool, str]:
    """Pay for a new call sign (chat !name): GP, at most once per cooldown."""
    now = time.time() if now is None else now
    last = float(st.get("renamed_at") or 0)
    if last and cooldown_s > 0 and now - last < cooldown_s:
        return False, f"wait:{int(cooldown_s - (now - last))}"
    if int(st.get("gp", 0)) < int(price):
        return False, "gp"
    st["gp"] = int(st.get("gp", 0)) - int(price)
    st["renamed_at"] = now
    _log(st, f"call sign change for {price} GP")
    return True, ""


def name_change_undo(st: dict, price: int) -> None:
    """The name could not be set after all: the GP back."""
    st["gp"] = int(st.get("gp", 0)) + int(price)
    st.pop("renamed_at", None)
    _log(st, f"call sign change refunded ({price} GP)")


def open_loadouts(st: dict) -> int:
    """How many of the ten loadouts this account has open: all, or for one made with "loadout_slots" on those and the bought."""
    return max(1, min(10, int(st.get("loadouts") or 10)))


def loadout_price() -> int:
    return max(0, int(settings().get("loadout_slot_chips") or 0))


def buy_loadout(st: dict) -> tuple[bool, str]:
    """The next loadout, for CHIPs. (True, "") or (False, why)."""
    n, price = open_loadouts(st), loadout_price()
    if n >= 10:
        return False, "all"
    if int(st.get("chips", 0)) < price:
        return False, "chips"
    st["chips"] = int(st.get("chips", 0)) - price
    st["loadouts"] = n + 1
    _log(st, f"loadout {n + 1} for {price} chips")
    return True, ""


# The store's Change Call Sign (goods 94043001, item 9404 "change_callsign",
# the owner Oct 28).
# Bought for GP it goes to Storage. Its Use there opens the game's call sign
# box (0x1402c08d0 notes the storage uid at +0x6fc0), and the name comes
# back in the Storage receive: b7 <u64 storage uid> <u32 0> <wstr8 name>
# (0x1401535e0). A plain receive (no name) leaves it where it is.
CALLSIGN_TICKET = 94043001


def is_ticket(goods) -> bool:
    try:
        return int(goods) == CALLSIGN_TICKET
    except (TypeError, ValueError):
        return False


def buy_ticket(st: dict, goods: int, price: int, now: float | None = None) -> tuple[bool, str, dict | None]:
    """A Change Call Sign bought in the store: GP, then into Storage.
    Returns (ok, reason, storage entry)."""
    if not is_ticket(goods):
        return False, "not for sale", None
    if int(st.get("gp", 0)) < int(price):
        return False, "gp", None
    entry = to_storage(st, int(goods), 0, now)
    if entry is None:
        return False, "storage full", None
    st["gp"] = int(st.get("gp", 0)) - int(price)
    _log(st, f"bought a Change Call Sign for {price} GP")
    return True, "", entry


def ticket_entry(st: dict, suid: int) -> dict | None:
    """The Storage entry with this uid if it is a Change Call Sign."""
    for e in st.get("storage") or []:
        if int(e.get("suid", -1)) == int(suid) and is_ticket(e.get("goods")):
            return e
    return None


def take_ticket(st: dict, suid: int) -> bool:
    """Use a Change Call Sign up (the new name is set)."""
    store = st.get("storage") or []
    for i, e in enumerate(store):
        if int(e.get("suid", -1)) == int(suid) and is_ticket(e.get("goods")):
            del store[i]
            _log(st, "used a Change Call Sign")
            return True
    return False


def box_price(goods: int):
    """(price, "gp" | "chips") of a box the CHIP Store sells, or None."""
    row = (data().get("box_shop") or {}).get(str(int(goods)))
    if not row:
        return None
    price = _price_for(goods, str(row[1]), int(row[0]))
    return (price, str(row[1])) if price is not None else None


def crate_open(st: dict, goods: int) -> bool:
    """The Revival Crate (tools/revival_camos.py) sells only once its camos
    are out (match_settings "revival_camos"), or to an account that owns
    everything with "test_camos"; every other box as before."""
    rc = data().get("revival_camos") or {}
    vault = (data().get("vault_case") or {}).get("goods")
    if vault and int(goods) == int(vault):
        # the Vault Case (tools/vault_case.py, Dec 1): only once the launcher that knows it is out
        ms = _match_settings()
        return bool(settings().get("vault_case")) or (bool(ms.get("test_camos")) and everything_unlocked(st))
    if int(goods) != int(rc.get("crate") or 0):
        return True
    ms = _match_settings()
    return bool(ms.get("revival_camos")) or (bool(ms.get("test_camos")) and everything_unlocked(st))


def attach_camos_on(st: dict) -> bool:
    """The Revival camos on attachments are out (match_settings "revival_attach_camos"), or this account owns
    everything with "test_camos"."""
    ms = _match_settings()
    return bool(ms.get("revival_attach_camos")) or (bool(ms.get("test_camos")) and everything_unlocked(st))


def buy_box(st: dict, goods: int, now: float | None = None) -> tuple[bool, str, dict | None]:
    """A box bought in the CHIP Store (Supply Box for 4,800 GP, the others
    for chips) goes to Storage, to be opened there like a level-up box.
    Oct 25, the owner: the buy was refused as "not for sale" and the client sat
    on "Purchase in progress" until "Time out". Returns (ok, reason,
    storage entry)."""
    bp = box_price(goods)
    if bp is None or not crate_open(st, goods):
        return False, "not for sale", None
    price, purse = bp
    if int(st.get(purse, 0)) < price:
        return False, purse, None
    entry = to_storage(st, int(goods), 0, now)
    if entry is None:
        return False, "storage full", None
    st[purse] = int(st.get(purse, 0)) - price
    _log(st, f"bought box {goods} for {price} {'GP' if purse == 'gp' else 'chips'}")
    return True, "", entry


def package_price(goods: int):
    """Chips of a package the store sells (no WP: Oct 26), or None."""
    row = (data().get("package_shop") or {}).get(str(int(goods)))
    return _price_for(goods, "chips", int(row[0])) if row else None


SEASON_NAMES = {(3, 4, 5): ("Spring", "Mar-May"), (6, 7, 8): ("Summer", "Jun-Aug"),
                (9, 10, 11): ("Autumn", "Sep-Nov"), (12, 1, 2): ("Winter", "Dec-Feb")}


def package_season(goods: int):
    """The months (1-12) a seasonal package sells in, or None for any month
    (progression_data "package_seasons": the owner's)."""
    months = (data().get("package_seasons") or {}).get(str(int(goods)))
    return tuple(int(m) for m in months) if months else None


def package_in_season(goods: int, now: float | None = None) -> bool:
    """(Nov 22, the owner, after two players' reports: the Winter packages refused in November) match_settings
    "packages_all_year": every seasonal package sells in any month; one per
    account still holds (buy_package)."""
    months = package_season(goods)
    if not months:
        return True
    if bool(_match_settings().get("packages_all_year", False)):
        return True
    return time.gmtime(time.time() if now is None else now).tm_mon in months


# Store goods the Store never shows (Dec 18; a tester). The game's store lists a goods by shop_info.xml's is_show (and the showcase,
# goods_status.xml); a client that sends PurchaseItem with a hidden goods' number was sold it all the same when one
# of our tables priced it: the retired Armory / Equipment packs (each of their boxes, with no drop table in the game,
# opened for 5,000 GP), character rental packs, gear packages. store_hidden.json (tools/build_store_hidden.py: the
# hidden goods of package_shop, shop, chip_shop and the guns, less the showcase, the seasonal packages, the 10+1
# bundles and what we sell on purpose) lists them; a store buy or a gift of one is refused as "not for sale". Boxes,
# GP packs, the Daily Store and chip rows aren't covered: they are sold whatever is_show says, on purpose.
# match_settings "store_hidden_refused" (default on; false = as before), "store_hidden_allow" (goods sold anyway).
STORE_HIDDEN_PATH = os.path.join(HERE, "store_hidden.json")
_STORE_HIDDEN: dict = {}


# (Dec 23) match_settings "original_tables" (on in the original copy): the game's own values where a table of ours was
# made from the launcher's copy (tools/original_tables.py): {"attach_allow", "item_camo", "store_hidden"}.
ORIGINAL_TABLES_PATH = os.path.join(HERE, "original_tables.json")
_ORIGINAL_TABLES: dict = {}


def original_table(name: str):
    """The game's own part of that table, or None (the setting off, no file)."""
    if _match_settings().get("original_tables") is not True:
        return None
    if not _ORIGINAL_TABLES:
        try:
            with open(ORIGINAL_TABLES_PATH, encoding="utf-8") as fh:
                doc = json.load(fh)
            _ORIGINAL_TABLES.update(doc, store_hidden=frozenset(int(g) for g in doc.get("store_hidden") or []))
        except (OSError, ValueError, TypeError):
            return None
    return _ORIGINAL_TABLES.get(name)


def store_hidden() -> frozenset:
    own = original_table("store_hidden")
    if own is not None:
        return own
    try:
        stamp = os.path.getmtime(STORE_HIDDEN_PATH)
    except OSError:
        return frozenset()
    if _STORE_HIDDEN.get("stamp") != stamp:
        try:
            with open(STORE_HIDDEN_PATH, encoding="utf-8") as fh:
                got = frozenset(int(g) for g in json.load(fh).get("goods", []))
        except (OSError, ValueError, TypeError):
            got = frozenset()
        _STORE_HIDDEN.update(stamp=stamp, goods=got)
    return _STORE_HIDDEN["goods"]


def store_refused(goods) -> bool:
    """Is goods one the Store never shows (store_hidden.json), refused to a store buy or a gift?"""
    ms = _match_settings()
    if ms.get("store_hidden_refused", True) is False:
        return False
    try:
        g = int(goods)
    except (TypeError, ValueError):
        return False
    if int(((data().get("shop") or {}).get(str(g)) or [0])[0]) in retired_items():
        return True                            # (Dec 23) out of the game here: the Karambit before "karambit_21244"
    if g in box_packs_off():
        return True
    allow = {int(x) for x in (ms.get("store_hidden_allow") or []) if str(x).strip().isdigit()}
    return g not in allow and g in store_hidden()


def sold_here(goods, now: float | None = None) -> bool:
    """(Dec 21) Does a store buy of goods go through on this server, for a player with the GP or CHIP? For the
    Showcase (login_flow.shop_showcase_msg)."""
    try:
        g = int(goods)
    except (TypeError, ValueError):
        return False
    if store_refused(g):
        return False
    if package_price(g) is not None:
        return package_in_season(g, now) and not (g in box_bundles() and not settings().get("sell_box_bundles", True))
    return any(price(g) is not None for price in (price_of_goods, chip_price_of_goods, box_price, gp_pack, chip_pack,
                                                functional_price, original_listing))


ONETIME_GOODS_PATH = os.path.join(HERE, "onetime_goods.json")
_ONETIME: dict = {}


def onetime_packages() -> set:
    """Packages sold once per account (shop_info is_onetime; the store's "1"
    by the price). tools/build_onetime_goods.py."""
    try:
        stamp = os.path.getmtime(ONETIME_GOODS_PATH)
    except OSError:
        return set()
    if _ONETIME.get("stamp") != stamp:
        try:
            with open(ONETIME_GOODS_PATH, encoding="utf-8") as fh:
                pk = {int(g) for g in json.load(fh).get("packages", [])}
        except (OSError, ValueError, TypeError):
            pk = set()
        _ONETIME.update(stamp=stamp, packages=pk)
    return _ONETIME["packages"]


_BOUGHT_PACKAGE_LOG = re.compile(r"^bought package (\d+) for ")


def bought_once(st: dict) -> list:
    """The one-time packages this account has bought, oldest first: the game
    shows them "In possession" (ShopInfo 71 01). Purchases from before Nov 2
    come from the account's log (only "bought_goods" from then on)."""
    once = onetime_packages()
    out: list = []
    for _t, text in st.get("log") or []:
        m = _BOUGHT_PACKAGE_LOG.match(str(text))
        if m:
            out.append(int(m.group(1)))
    out += [int(g) for g in st.get("bought_goods") or []]
    seen: set = set()
    return [g for g in out if g in once and not (g in seen or seen.add(g))]


# Dec 1 (a player, not every case has one; the owner): the
# store packages of 11 of one box (the "... Box 10+1" ones; the Collection Box 10 and Costume Box Package stay). Settings "sell_box_bundles": false stops selling
# them; the launcher's store hides them (make_client_patches.hide_box_bundles). Bought ones still open as before.
_BUNDLES: dict = {"key": None, "set": frozenset()}


def box_bundles() -> frozenset:
    d = data()
    if _BUNDLES["key"] is not d:
        out = set()
        for g, row in (d.get("package_shop") or {}).items():
            inside = [int(x) for x in (row[1] if isinstance(row, list) and len(row) > 1 else []) if not isinstance(x, list)]
            if len(inside) == 11 and len(set(inside)) == 1 and (d.get("boxes") or {}).get(str(inside[0])) is not None:
                out.add(int(g))
        _BUNDLES.update(key=d, set=frozenset(out))
    return _BUNDLES["set"]


_BOX_PACKS: dict = {"key": None, "set": frozenset()}


def box_packs_off() -> frozenset:
    """The packages of ten or more of one box that don't sell here ("sell_box_packs")."""
    sell = settings().get("sell_box_packs", 1)
    if sell and not isinstance(sell, list):
        return frozenset()
    d = data()
    if _BOX_PACKS["key"] is not d:
        out = set()
        for g, row in (d.get("package_shop") or {}).items():
            inside = [x for x in (row[1] if isinstance(row, list) and len(row) > 1 else []) if not isinstance(x, list)]
            if len(inside) >= 10 and len(set(inside)) == 1 and str(inside[0]) in (d.get("boxes") or {}):
                out.add(int(g))
        _BOX_PACKS.update(key=d, set=frozenset(out))
    return _BOX_PACKS["set"] - frozenset(sell or ())


def buy_package(st: dict, goods: int, now: float | None = None) -> tuple:
    """A package for chips goes to Storage, opened there into all it holds.
    (ok, why, Storage entry). A one-time package goes once per account, as
    in the game (Nov 2: the store greys it out once ShopInfo lists it)."""
    price = package_price(goods)
    if price is None:
        return False, "not for sale", None
    if int(goods) in box_bundles() and not settings().get("sell_box_bundles", True):
        return False, "not for sale", None
    if not package_in_season(goods, now):
        return False, "season", None
    if int(goods) in onetime_packages() and int(goods) in bought_once(st):
        return False, "bought once", None
    if int(st.get("chips", 0)) < price:
        return False, "chips", None
    entry = to_storage(st, int(goods), 0, now)
    if entry is None:
        return False, "storage full", None
    st["chips"] = int(st.get("chips", 0)) - price
    st.setdefault("bought_goods", []).append(int(goods))
    _log(st, f"bought package {goods} for {price} chips")
    return True, "", entry


def is_package(goods) -> bool:
    """A package Storage opens: the store's, the passes' step packages, and with "level_packages" the level-1 one
    (Dec 17: receive() checked only the first two, so the level-1 package was still paid as 5,000 GP)."""
    g = str(int(goods))
    return (g in (data().get("package_shop") or {}) or g in (data().get("pass_packages") or {})
            or bool(outfit_package(g)) or bool(settings().get("level_packages") and g in (data().get("level_packages") or {})))


def open_package(st: dict, goods: int, now: float | None = None) -> dict:
    """Everything a package holds: items kept, GP and chips paid, boxes into
    Storage to be opened there."""
    inside = ((data().get("package_shop") or {}).get(str(int(goods))) or [0, []])[1]
    if not inside:      # a battle pass step's package (the original passes' emblem + title)
        inside = (data().get("pass_packages") or {}).get(str(int(goods))) or []
    if not inside:      # a pass's outfit package ("gear_free" 0)
        inside = outfit_package(goods)
    if not inside and settings().get("level_packages"):     # the level-1 reward's package (Dec 17)
        inside = (data().get("level_packages") or {}).get(str(int(goods))) or []
    if timed_on():          # its rentals too (Dec 17: the level-1 package's 13 seven-day goods...)
        extra = [int(g) for g in (data().get("timed_package_goods") or {}).get(str(int(goods))) or []]
        if _timed_once():       # only those the package doesn't list already
            have = [int(g) for g in inside if not isinstance(g, list)]
            for g in list(extra):
                if g in have:
                    have.remove(g)
                    extra.remove(g)
        inside = list(inside) + extra
    got, stored = [], []
    for g in inside:
        if is_box(g):
            e = to_storage(st, int(g), 0, now)
            if e is not None:
                stored.append(e)
            continue
        r = grant_goods(st, int(g), "package")
        if r:
            got.append(r)
    _log(st, f"opened package {goods}: {len(got)} paid, {len(stored)} boxes to Storage")
    return {"ok": True, "got": {"package": int(goods), "items": got}, "storage": stored}


def gp_pack(goods: int):
    """(GP, chips price) of GP the CHIP Store sells for chips, or None."""
    row = (data().get("gp_packs") or {}).get(str(int(goods)))
    if not row:
        return None
    price = _price_for(goods, "chips", int(row[1]))
    return (int(row[0]), price) if price is not None else None


def buy_gp_pack(st: dict, goods: int) -> tuple[bool, str, int]:
    """GP bought with chips ("GP 5,000" for 20 chips ... "GP 250,000 +
    150,000" for 1,000): paid at once. Oct 25, a player's report.
    Returns (ok, reason, GP)."""
    pack = gp_pack(goods)
    if pack is None:
        return False, "not for sale", 0
    gp, price = pack
    if int(st.get("chips", 0)) < price:
        return False, "chips", 0
    st["chips"] = int(st.get("chips", 0)) - price
    st["gp"] = int(st.get("gp", 0)) + gp
    _log(st, f"bought {gp} GP for {price} chips")
    return True, "", gp


# The store's own CHIP packs, goods -> chips (shop_info.xml, item category 9002: "Chip 10" ... "Chip 1,000 + 300"),
# bought with W Coin in the original. With "chip_packs_for_gp" each costs its chips x gp_per_chip GP, what !chips takes
# for as many; the launcher shows that price (tools/make_client_patches.py CHIP_PACK_GOODS).
CHIP_PACKS = {92873001: 10, 92883001: 53, 92893001: 108, 92903001: 173, 92913001: 300, 92923001: 613, 92933001: 938,
              92943001: 1300}


def chip_pack(goods: int):
    """(chips, GP price) of a CHIP pack sold for GP here, or None."""
    s = settings()
    try:
        chips, rate = CHIP_PACKS.get(int(goods)), int(s.get("gp_per_chip") or 0)
    except (TypeError, ValueError):
        return None
    if not chips or rate <= 0 or not s.get("chip_packs_for_gp"):
        return None
    return chips, chips * rate


def buy_chip_pack(st: dict, goods: int) -> tuple[bool, str, int]:
    """A CHIP pack for GP, paid at once as !chips. Returns (ok, reason, chips)."""
    pack = chip_pack(goods)
    if pack is None:
        return False, "not for sale", 0
    r = gp_to_chips(st, pack[0], pack[1] // pack[0])
    return bool(r["ok"]), r["reason"], r["chips"]


# The store's Functional items for GP (Dec 17 ask), goods -> GP: the original's W Coin price at the store's own rates,
# 100 W Coin a chip (shop_info.xml's CHIP goods) and gp_per_chip's 2,000 GP a chip, so W x 20. The Battle Pass Boost had
# no price of its own: a day's EXP boost. The boosts go to Storage and are switched on there, as the ones a pass pays.
# The resets work at the purchase (the store asks before it buys): kept in Storage, a Receive All would wipe a record.
# Clan mark and clan name changes aren't here: Manage Clan does both for nothing (login_flow.clan_msg 6a 05).
FUNCTIONAL_GP = {94013001: 98000, 94023001: 98000, 94033001: 158000,           # K/D, battle record, the whole record
                 94112002: 9800, 94112001: 58000, 94112003: 178000,             # GP +30 %: 1, 7, 30 days
                 94142002: 9800, 94142001: 58000, 94142003: 178000,             # EXP +30 %
                 96292001: 9800}                                               # Battle Pass points +100 %, 1 h
RECORD_RESETS = {94013001: ("kd",), 94023001: ("battles",), 94033001: ("kd", "battles")}
RECORD_PARTS = {"kd": ("kills", "deaths", "assists", "headshots", "most_kills", "best_kdr"),
                "battles": ("matches", "wins", "seconds", "win_streak", "lose_streak")}


def functional_price(goods: int):
    """GP price of a Functional item sold here, or None."""
    try:
        price = FUNCTIONAL_GP.get(int(goods))
    except (TypeError, ValueError):
        return None
    return price if price and settings().get("functional_for_gp") else None


def reset_record(st: dict, parts) -> bool:
    """Zero these parts (RECORD_PARTS) of the account's career record, modes and maps; False when there is nothing in
    them. The record as it was is kept once (st["record_before"]) for a mistake."""
    rec = st.get("record") or {}
    rows = [row for t in ("modes", "maps") for row in (rec.get(t) or {}).values()]
    keys = [k for p in parts for k in RECORD_PARTS[p]]
    if not any(row.get(k) for row in rows for k in keys):
        return False
    st["record_before"] = json.loads(json.dumps(rec))
    for row in rows:
        for k in keys:
            if k in row:
                row[k] = 0
    if "kd" in parts:
        for matches in (rec.get("recent") or {}).values():
            for m in matches:
                m[0] = m[1] = 0                  # (kills, deaths; the point log's GP and XP stay)
    st["record_resets"] = int(st.get("record_resets", 0)) + 1
    return True


def buy_functional(st: dict, goods: int, now: float | None = None):
    """(ok, reason, storage entry or None): a boost into Storage, a reset done at once."""
    price = functional_price(goods)
    if price is None:
        return False, "not for sale", None
    goods, entry = int(goods), None
    if int(st.get("gp", 0)) < price:
        return False, "gp", None
    if goods in RECORD_RESETS:
        if not reset_record(st, RECORD_RESETS[goods]):
            return False, "nothing to reset", None
    else:
        entry = to_storage(st, goods, 0, now)
        if entry is None:
            return False, "storage full", None
    st["gp"] = int(st.get("gp", 0)) - price
    _log(st, f"bought functional {goods} for {price} GP")
    return True, "", entry


GP_CHIPS_MAX = 100000      # chips in one trade


def gp_to_chips(st: dict, chips, rate: int) -> dict:
    """Chips bought with GP, one way (Oct 29: 2,000 GP a chip;
    chat !chips N). chips: a count, or "all" for as many as the GP pays for.
    {"ok", "reason" ("off" | "amount" | "gp"), "chips", "gp" (GP paid)}."""
    rate = int(rate)
    if rate <= 0:
        return {"ok": False, "reason": "off", "chips": 0, "gp": 0}
    have = int(st.get("gp", 0))
    if chips == "all":
        chips = min(GP_CHIPS_MAX, have // rate)
        if chips <= 0:
            return {"ok": False, "reason": "gp", "chips": 0, "gp": 0}
    try:
        chips = int(chips)
    except (TypeError, ValueError):
        chips = 0
    if not 0 < chips <= GP_CHIPS_MAX:
        return {"ok": False, "reason": "amount", "chips": 0, "gp": 0}
    cost = chips * rate
    if have < cost:
        return {"ok": False, "reason": "gp", "chips": 0, "gp": 0}
    st["gp"] = have - cost
    st["chips"] = int(st.get("chips", 0)) + chips
    _log(st, f"traded {cost} GP for {chips} chips")
    return {"ok": True, "reason": "", "chips": chips, "gp": cost}


def _buy_shop_item(st: dict, goods: int) -> tuple[bool, str, list]:
    """An attachment skin the official shop sold for GP for good
    (progression_data "shop": goods -> [item, price]; 367 of them, 20,000
    GP each). Players got "not for sale" for them (Oct 24 evening, the
    first evening of progression for everyone). Bought, it can be put on at
    once, whatever the gun's weapon level."""
    row = (data().get("shop") or {}).get(str(int(goods)))
    purse = "gp"
    if not row:
        # goods the official shop sold for chips (Oct 25 vote: chips from
        # challenges and achievements, spent in the shop)
        row, purse = (data().get("chip_shop") or {}).get(str(int(goods))), "chips"
    if not row:
        if str(int(goods)) in (data().get("collection") or {}):
            return claim_collection(st, goods)
        if original_listing(goods) is not None:
            return buy_listing(st, goods)
        return False, "not for sale", []
    item, price = int(row[0]), int(row[1])
    price = _price_for(goods, purse, _skin_price(goods, purse, price))
    if price is None:
        return False, "not for sale", []          # (original_prices) the game didn't sell it for this purse
    if item in retired_items():
        return False, "not for sale", []
    if item in owned_for_good(st):
        return False, "owned", []
    if item in set((data().get("revival_attach_camos") or {}).get("items") or ()) and not attach_camos_on(st):
        return False, "not for sale", []          # (Dec 2) not out yet: only a newer launcher has them
    why = skin_sale_rule(item)
    if why:
        return False, why, []
    if st.get(purse, 0) < price:
        return False, purse, []
    before = owned_for_good(st)
    st[purse] = int(st.get(purse, 0)) - price
    st.setdefault("owned", []).append(item)
    st.setdefault("bought", []).append(item)
    _log(st, f"bought item {item} for {price} {'GP' if purse == 'gp' else 'chips'}")
    return True, "", sorted(owned_for_good(st) - before)


def claim_collection(st: dict, goods: int) -> tuple[bool, str, list]:
    """The Collection screen's Buy (Oct 26, the owner):
    the skin, free, once the player owns its condition skins (kept, not
    used up), with its own attachment (progression_data "collection":
    goods -> [item, condition items, extra items]). The game sends it as
    the store's PurchaseItem 58 00 <goods>."""
    row = (data().get("collection") or {}).get(str(int(goods)))
    if not row:
        return False, "not for sale", []
    item, conds, extra = int(row[0]), [int(x) for x in row[1]], [int(x) for x in row[2]]
    have = owned_for_good(st)
    if item in have:
        return False, "owned", []
    if not all(c in have for c in conds):
        return False, "collection", []
    st.setdefault("owned", []).extend(x for x in [item] + extra if x not in have)
    st.setdefault("bought", []).extend(x for x in [item] + extra if x not in have)
    _log(st, f"claimed collection item {item}")
    return True, "", sorted(owned_items(st) - have)


_SKINS = {"key": None, "map": {}}
_SKIN_GUN = {"key": None, "map": {}}


def skin_gun_bases(have: set) -> set:
    """The plain guns whose skin the player has (any skin of the gun).
    the owner Nov 2 (a player): a Supply Box paid the plain VSS
    to a player with the MultiCam VSS; to a player both are "a VSS"."""
    d = data()
    if _SKIN_GUN["key"] is not d:
        _SKIN_GUN["map"] = {int(sk[0]): int(w["base"]) for w in d.get("weapons", {}).values()
                            if w.get("base") for sk in w.get("skins", [])}
        _SKIN_GUN["key"] = d
    m = _SKIN_GUN["map"]
    return {m[i] for i in have if i in m}


def _skin_of(item: int):
    """(grade, unlock type) of a gun skin, or None."""
    d = data()
    if _SKINS["key"] is not d:
        _SKINS["map"] = {int(sk[0]): (int(sk[1]) if len(sk) > 1 else 0, int(sk[2]) if len(sk) > 2 else 0)
                         for w in d.get("weapons", {}).values() for sk in w.get("skins", [])}
        _SKINS["key"] = d
    return _SKINS["map"].get(int(item))


def unlock_of_goods(goods: int):
    """How the store's unsold attachment goods are had instead: ("level",
    [weapon levels]) for an attachment that comes with a gun's weapon level
    (weapon_levels rewards), ("challenge", None) for an attachment camo a
    challenge unlocks, else None. The store lists them with a price of 0
    and a Buy button (shop_info is_show true, is_sell false: the same in
    the official data), and the buy was refused with "This one isn't sold
    in the store." and nothing else (Oct 28). Store goods are <item> x 10000 + n."""
    item = str(int(goods) // 10000)
    d = data()
    levels = sorted({int(w["rewards"][item]) for w in (d.get("weapon_levels") or {}).values()
                     if item in (w.get("rewards") or {})})
    if levels:
        return "level", levels
    if item in ((d.get("attachments") or {}).get("challenge") or {}):
        return "challenge", None
    return None


def skin_sale_rule(item: int) -> str:
    """Why the store doesn't sell this skin ("" if it does): Gold and Nebula
    are earned, the top grade comes from boxes."""
    s = settings()
    info = _skin_of(item)
    if not info or not s["skin_rarity_rules"]:
        return ""
    grade, kind = info
    if kind in EARNED_SKIN_KINDS:
        return "earned"
    if grade >= int(s["box_only_grade"]):
        return "boxes only"
    return ""


# (Dec 19; checklist 232, the owner: the public release goes back to the original store prices) match setting
# "original_prices" (on in original_settings.json; unset on the Revival servers): every store price is the game's own,
# shop_info.xml less its goods_status sale, as the client shows it (original_prices.json, tools/original_prices.py).
# No 25% chip cut, no WP goods for chips, none of the Revival's own goods: a goods the game didn't price in that purse
# isn't sold for it. Off: the Revival tables, as before.
ORIGINAL_PRICES_PATH = os.path.join(HERE, "original_prices.json")
_ORIGINAL_PRICES: list = [None]


def original_prices_on() -> bool:
    return bool(_match_settings().get("original_prices"))


def game_price(goods: int, purse: str):
    """The game's own price of goods in "gp" or "chips" ("chip" too), or None (not priced in that purse)."""
    if _ORIGINAL_PRICES[0] is None:
        try:
            with open(ORIGINAL_PRICES_PATH, encoding="utf-8") as fh:
                doc = json.load(fh)
        except (OSError, ValueError):
            doc = {}
        _ORIGINAL_PRICES[0] = doc if isinstance(doc, dict) else {}
    table = _ORIGINAL_PRICES[0].get("gp" if purse == "gp" else "chips") or {}
    p = table.get(str(int(goods)))
    return int(p) if p else None


def _price_for(goods: int, purse: str, price):
    """price as the Revival tables have it, or with original_prices on the game's own (None: not sold)."""
    if price is None or not original_prices_on():
        return price
    return game_price(goods, purse)


def _skin_price(goods: int, purse: str, price: int) -> int:
    """(Dec 2, the owner: every skin of a rarity costs the same, round numbers; tools/skin_prices.py) the skin's price
    for its rarity once match_settings "uniform_skin_prices" is on (the public launcher whose store shows them is
    out), else the price it had"""
    if not _match_settings().get("uniform_skin_prices"):
        return price
    row = ((data().get("skin_prices") or {}).get(purse) or {}).get(str(int(goods)))
    return int(row[1]) if row else price


def price_of_goods(goods: int):
    """GP price of anything the shop sells here (a gun or a shop item)."""
    p = price_of(goods)
    if p is not None:
        return p
    row = (data().get("shop") or {}).get(str(int(goods)))
    return _price_for(goods, "gp", _skin_price(goods, "gp", int(row[1]))) if row else None


def chip_price_of_goods(goods: int):
    """Chips price of goods the shop sold for chips, or None."""
    row = (data().get("chip_shop") or {}).get(str(int(goods)))
    return _price_for(goods, "chips", _skin_price(goods, "chips", int(row[1]))) if row else None


# ---------------------------------------------------------------- timed (rental) items (Dec 17)
def timed_on() -> bool:
    return bool(settings().get("timed_items"))


def timed_goods(goods):
    """(item, seconds) of a timed goods the server gives with "timed_items" on, else None."""
    if not timed_on():
        return None
    try:
        row = (data().get("timed_goods") or {}).get(str(int(goods)))
        if not row and settings().get("rentals_sold"):
            row = (original_goods().get("rentals") or {}).get(str(int(goods)))
    except (TypeError, ValueError):
        return None
    return (int(row[0]), int(row[1])) if row else None


def timed_active(st: dict, now: float | None = None) -> set:
    """Items the player has on time that hasn't run out."""
    now = time.time() if now is None else float(now)
    out = set()
    for item, end in (st.get("timed") or {}).items():
        try:
            if float(end) > now:
                out.add(int(item))
        except (TypeError, ValueError):
            continue
    return out


def rental_marks(st: dict) -> dict:
    """{item: its goods and end, or "kept"} of the account's rentals, to see what a reward did to them."""
    if not timed_on():
        return {}
    kept = owned_raw(st)
    goods = st.get("timed_goods") or {}
    return {int(i): "kept" if int(i) in kept else (goods.get(str(i)), end) for i, end in (st.get("timed") or {}).items()}


def rental_changes(before: dict, st: dict) -> set:
    """The items whose rental started, grew or became the player's for good since before (rental_marks): the game needs
    their record again, or it goes on counting down the old time (Dec 23)."""
    return {i for i, m in rental_marks(st).items() if before.get(i) != m}


# Rentals of what every inventory has (Dec 18). 20 of the 49 rental items are items the server gives
# every account for good (free_items, FREE_BULLETS / FREE_WEAPONS / FREE_CHARMS: the characters Sarah Browning,
# Kalli, Hawk..., the four special bullets, an emote, the Ember Pumpkin Head). With "timed_items" on they were filed
# as rentals: the inventory record counted them down (state 3, durability = seconds left) and, once the time ran
# out, said "expired" (state 4, 0 left) at every login, for an item the account still has. Now such an item stays
# for good, as one the player owns already (no rental, no record). match_settings "timed_free_for_good" (default
# on; false = as before).
def _for_good_items() -> set:
    if _match_settings().get("timed_free_for_good", True) is False:
        return set()
    return free_gear() | set(free_bullets()) | set(FREE_WEAPONS)


def grant_timed(st: dict, goods: int, now: float | None = None) -> dict:
    """Give a timed goods: its item until now + its period, or the period added to a running one (the game's
    is_overlap). An item the player has for good stays for good (nothing changes)."""
    tg = timed_goods(goods)
    if tg is None:
        return {}
    item, secs = tg
    if item in owned_raw(st) | _for_good_items():
        return {"item": item, "timed": 0}
    now = time.time() if now is None else float(now)
    t = st.setdefault("timed", {})
    try:
        old = float(t.get(str(item), 0))
    except (TypeError, ValueError):
        old = 0.0
    end = int(max(now, old) + secs)
    t[str(item)] = end
    st.setdefault("timed_goods", {})[str(item)] = int(goods)     # the period goods the game is told (B7 record)
    _log(st, f"timed goods {goods}: item {item} until {end}")
    return {"item": item, "timed": secs, "end": end}


def timed_records(st: dict, now: float | None = None) -> dict:
    """{item: (period goods, seconds left)} for the inventory's B7 records (ironsight.exe 0x1402843a0: a goods of
    maintenance type 2 shows durability minus the time since it arrived; Dec 17, read by a tester). Ended rentals
    (still in st["timed"], or swept and in st["timed_ended"]) come with 0 left. An item owned for good is left out."""
    if not timed_on():
        return {}
    now = time.time() if now is None else float(now)
    perm = owned_raw(st) | _for_good_items()
    goods_of = st.get("timed_goods") or {}
    by_item = {}
    for g, row in (data().get("timed_goods") or {}).items():
        by_item.setdefault(int(row[0]), int(g))
    out = {}

    def goods(item):
        return int(goods_of.get(str(item)) or by_item.get(int(item)) or 0)
    for item, end in (st.get("timed") or {}).items():
        try:
            item, left = int(item), int(float(end) - now)
        except (TypeError, ValueError):
            continue
        if item not in perm and goods(item):
            out[item] = (goods(item), max(0, left))
    for item in st.get("timed_ended") or []:
        if int(item) not in out and int(item) not in perm and goods(item):
            out[int(item)] = (goods(item), 0)
    return out


def expire_timed(st: dict, now: float | None = None) -> list:
    """Take ended timed items off the player's list. Returns the items that ended."""
    t = st.get("timed")
    if not t:
        return []
    now = time.time() if now is None else float(now)
    gone = []
    for item, end in list(t.items()):
        try:
            ended = float(end) <= now
        except (TypeError, ValueError):
            ended = True
        if ended:
            del t[item]
            gone.append(int(item))
    if gone:
        _log(st, f"timed items ended: {sorted(gone)}")
    return sorted(gone)


# The rentals' rows and goods once (Dec 18, end-to-end store tests on the original copy). The
# timed tables (tools/patch_timed_goods.py) list every period goods of a package or a box; 17 of the 18 packages and
# 1 of the 5 boxes already list the same goods in their own tables (package_shop / boxes, as an "item" row), so with
# "timed_items" on they were given twice: Package 91193001 ("1 week" of item 6506) gave two weeks, and box 95853001
# had the Ember Pumpkin Head twice in its draw (45 + 45 of 4,145 instead of the game's 45 of 4,100), once for good
# and once for its week. Now a package's timed goods are added only past those it lists already, and a box's timed
# row takes the place of its own row of the same goods. match_settings "timed_rows_once" (default on; false = as
# before). Nothing changes without "timed_items" (our servers).
def _timed_once() -> bool:
    return _match_settings().get("timed_rows_once", True) is not False


# The game's own boxes (Dec 23, progression setting "original_boxes"; see tools/original_boxes.py). Read only by a server
# that has the setting on.
ORIGINAL_BOXES_PATH = os.path.join(HERE, "original_boxes.json")
_ORIGINAL_BOXES: dict = {"stamp": None, "boxes": {}, "choice": frozenset(), "items": frozenset()}


def original_boxes() -> dict:
    """{"boxes": {goods: rows}, "choice": the boxes to pick from, "items": every item they give}; {} with the setting
    off or the file missing (then our boxes, as before)."""
    if not settings().get("original_boxes"):
        return {}
    kept = _ORIGINAL_BOXES
    try:
        stamp = os.path.getmtime(ORIGINAL_BOXES_PATH)
        if kept["stamp"] != stamp:
            with open(ORIGINAL_BOXES_PATH, encoding="utf-8") as fh:
                doc = json.load(fh)
            boxes = doc["boxes"]
            kept.update(boxes=boxes, choice=frozenset(int(b) for b in doc.get("choice") or []), stamp=stamp,
                        items=frozenset(int(r[4]) for rows in boxes.values() for r in rows))
    except (OSError, ValueError, KeyError, TypeError, IndexError):
        return {}
    return kept if kept["boxes"] else {}


def box_only_items() -> frozenset:
    """Items the server hides from everyone (NO_DROP_ITEMS) that the game's own boxes give: with "original_boxes" they
    belong to the accounts that drew them, and to nobody else."""
    return NO_DROP_ITEMS & original_boxes().get("items", frozenset())


def with_skin_adds(goods, rows):
    return rows


def _box_table(goods) -> list:
    """A box's drop rows; with "timed_items" on, its timed rows too (and boxes only timed rows make). With
    "original_boxes" on, the game's own."""
    own = (original_boxes().get("boxes") or {}).get(str(int(goods)))
    if own is not None:
        return [list(r) for r in own if r[3] != "timed" or timed_on()]
    rows = with_skin_adds(goods, (data().get("boxes") or {}).get(str(int(goods))))
    if timed_on():
        extra = (data().get("timed_box_rows") or {}).get(str(int(goods)))
        if extra:
            if _timed_once():
                timed = {int(r[0]) for r in extra}
                rows = [list(r) for r in rows or [] if int(r[0]) not in timed] + [list(r) for r in extra]
            else:
                rows = list(rows or []) + [list(r) for r in extra]
    return list(rows or [])


def is_box(goods) -> bool:
    try:
        return bool(_box_table(goods))
    except (TypeError, ValueError):
        return False


def grant_goods(st: dict, goods: int, why: str = "") -> dict:
    """Pay out one reward goods: GP, chips, an item (a skin, an emblem...),
    a box (as GP for now). Returns what was given."""
    if timed_goods(goods) is not None:
        return grant_timed(st, goods)        # a rental, for its time ("timed_items")
    g = data().get("goods", {}).get(str(goods))
    s = settings()
    if g is None:
        amount = data().get("_gp_by_goods", {}).get(int(goods))
        item = int(goods) // 10000             # goods are <item> x 10000 + n
        if amount is None and not s.get("gear_free", 1) and str(item) in (data().get("positions") or {}):
            if item in owned_items(st):        # a piece of an outfit package ("gear_free" 0)
                return {}
            st.setdefault("owned", []).append(item)
            return {"item": item}
        if amount is None:
            return {}
        g = {"kind": "gp", "amount": amount, "item": 9001, "name": f"{amount} GP"}
    kind = g["kind"]
    if int(goods) in (data().get("_boost_goods") or {}):
        return {"boost": activate_boost(st, goods)}      # a boost goes on at once
    if kind == "gp":
        st["gp"] = int(st.get("gp", 0)) + int(g["amount"])
        return {"gp": int(g["amount"])}
    if kind == "chip":
        st["chips"] = int(st.get("chips", 0)) + int(g["amount"])
        return {"chips": int(g["amount"])}
    item = int(g["item"])
    positions = data().get("positions") or {}
    if kind == "box" or (kind == "item" and positions and str(item) not in positions):
        # a box, or a box / package the inventory has no place for (the
        # level 2-10 rewards: "B Level Primary Box", the choice boxes):
        # paid as GP for now
        gp = int(s["box_gp"].get(str(goods), s["default_box_gp"]))
        st["gp"] = int(st.get("gp", 0)) + gp
        return {"gp": gp, "box": g["name"]}
    item = retired_items().get(item, item) or item      # a retired item: what replaced it
    if item not in st.setdefault("owned", []):
        st["owned"].append(item)
        return {"item": item, "name": g["name"]}
    return {}


# ---------------------------------------------------------------- Storage
# Level-up, challenge and daily mission rewards go to the player's Storage
# (as on the official servers: UpdateStorage dd), to be taken out there
# (Receive / Receive All). A reward the inventory can't hold (a box, a choice
# box) is filed as the GP it pays for now, so Storage shows "5000 GP".
STORAGE_UID_BASE = 0x40000000
SOURCE_LEVEL, SOURCE_CHALLENGE, SOURCE_DAILY, SOURCE_MISSION = 1, 2, 30, 3
STORAGE_MAX = 500


def _storable(goods: int):
    """(goods, kind, amount) as it goes into Storage, or None."""
    if is_ticket(goods):
        return int(goods), "ticket", 1      # Change Call Sign: used with a name (login_flow.callsign_ticket)
    if int(goods) in (data().get("_boost_goods") or {}):
        return int(goods), "item", 1        # a boost: switched on when it is used
    if timed_goods(goods) is not None:
        return int(goods), "item", 1        # a rental ("timed_items"): given for its time when received
    if timed_on() and str(int(goods)) in (data().get("timed_box_rows") or {}):
        return int(goods), "box", 1         # a box of rentals only ("timed_items")
    if str(int(goods)) in (original_boxes().get("boxes") or {}):
        return int(goods), "box", 1         # any box of the game's ("original_boxes")
    if outfit_package(goods):
        return int(goods), "package", 1     # a pass's outfit package ("gear_free" 0)
    g = data().get("goods", {}).get(str(goods))
    if g is None:
        amount = data().get("_gp_by_goods", {}).get(int(goods))
        return (int(goods), "gp", amount) if amount is not None else None
    positions = data().get("positions") or {}
    kind = g["kind"]
    if str(goods) in (data().get("boxes") or {}):
        return int(goods), "box", 1         # a random box: opened from Storage (open_box)
    if str(goods) in (data().get("package_shop") or {}) or str(goods) in (data().get("pass_packages") or {}):
        return int(goods), "package", 1     # a package: opened from Storage (open_package)
    if settings().get("level_packages") and str(goods) in (data().get("level_packages") or {}):
        return int(goods), "package", 1     # the level-1 package (settings "level_packages")
    if kind == "box" or (kind == "item" and positions and str(g["item"]) not in positions):
        s = settings()
        gp = int(s["box_gp"].get(str(goods), s["default_box_gp"]))
        gg = data().get("gp_goods", {}).get(str(gp))
        if gg is None:
            return None
        return int(gg), "gp", gp
    return int(goods), kind, int(g.get("amount") or 1)


# Gifts from an admin (Oct 29, the owner;
# chat "!gift CallSign ..."): GP and CHIPs straight into the wallet, goods
# into Storage like any reward.
GIFT_GP_MAX, GIFT_CHIPS_MAX, GIFT_GOODS_MAX = 10_000_000, 100_000, 20
# unlimited (match settings "gift_unlimited"): no per-gift cap, only what the
# game can show: the wallet goes to the game as u32 (wallet_msg), so GP / CHIPs stop at WALLET_MAX; goods up to a
# full Storage.
WALLET_MAX = 4_000_000_000
SOURCE_GIFT = 0


def gift(st: dict, kind: str, amount=1, goods=None, now: float | None = None, unlimited: bool = False) -> dict:
    """{"ok", "reason" ("amount", "goods", "full", "wallet"), "gp"/"chips"/"storage"}."""
    try:
        n = int(amount)
    except (TypeError, ValueError):
        return {"ok": False, "reason": "amount"}
    if kind in ("gp", "chips"):
        top = WALLET_MAX if unlimited else GIFT_GP_MAX if kind == "gp" else GIFT_CHIPS_MAX
        if not 0 < n <= top:
            return {"ok": False, "reason": "amount"}
        if int(st.get(kind, 0)) + n > WALLET_MAX:
            return {"ok": False, "reason": "wallet"}
        st[kind] = int(st.get(kind, 0)) + n
        return {"ok": True, kind: n}
    if kind == "item":
        # an item with no goods of its own, straight into the inventory (Nov 1,
        # the owner: the Veteran Karambit Knife, item 31476, for a veteran: no shop,
        # box or reward has it, so it had no goods number to gift)
        try:
            item = int(goods)
        except (TypeError, ValueError):
            return {"ok": False, "reason": "goods"}
        if str(item) not in (data().get("positions") or {}):
            return {"ok": False, "reason": "goods"}
        owned = st.setdefault("owned", [])
        if item in owned:
            return {"ok": False, "reason": "owned"}
        owned.append(item)
        return {"ok": True, "item": item}
    if kind != "goods" or not 0 < n <= (STORAGE_MAX if unlimited else GIFT_GOODS_MAX):
        return {"ok": False, "reason": "amount"}
    try:
        goods = int(goods)
    except (TypeError, ValueError):
        return {"ok": False, "reason": "goods"}
    if _storable(goods) is None:
        return {"ok": False, "reason": "goods"}
    entries = []
    for _ in range(n):
        e = to_storage(st, goods, SOURCE_GIFT, now)
        if e is None:
            break
        entries.append(e)
    if not entries:
        return {"ok": False, "reason": "full"}
    return {"ok": True, "storage": entries}


# Store gifts (Nov 14, the owner;
# a player, Nov 12, "wrong currency displayed").
# The store's Gift popup sends PurchaseItem 58 00 <u32 goods> <u32 the
# recipient's account id> <u16 their level> <B1Str ""> (13 bytes,
# 0x14018e0e9): the id and level come from the popup's player search, our
# CheckExistCallsign 6b answer (popup handler 0x14018ceb0 case 0x6b). The
# bought goods goes to the recipient's Storage with source 6 and the
# sender's name: the game greets them with "Agent %s has sent you a gift.
# Check your Storage." (msg0010200, 0x140206156). The sender pays what the
# store asks for that goods; one-time packages and GP packs aren't gifted.
SOURCE_PLAYER_GIFT = 6
GIFT_NAME_CHARS = 16          # the Storage record's name: 0x22 bytes of UTF-16 at most (0x140272324)


def gift_offer(goods: int, ticket_price: int | None = None) -> dict:
    """What the store's Gift of goods costs: {"price", "purse" ("gp" or
    "chips"), "item" (an item to hand over when it isn't Storage goods of
    its own)}, or {"reason"}."""
    goods = int(goods)
    if is_ticket(goods):
        return {"price": int(ticket_price), "purse": "gp"} if ticket_price else {"reason": "not for sale"}
    bp = box_price(goods)
    if bp is not None:
        return {"price": bp[0], "purse": bp[1]}
    pk = package_price(goods)
    if pk is not None:
        if goods in onetime_packages():
            return {"reason": "one per account"}
        return {"price": pk, "purse": "chips"}
    if gp_pack(goods) is not None or chip_pack(goods) is not None or functional_price(goods) is not None:
        return {"reason": "not giftable"}
    gid = gun_for_goods(goods)
    if gid is not None:
        w = data()["weapons"][str(gid)]
        return {"price": int(w.get("price") or 0), "purse": "gp", "item": int(w["base"])}
    for table, purse in (("shop", "gp"), ("chip_shop", "chips")):
        row = (data().get(table) or {}).get(str(goods))
        if row:
            why = skin_sale_rule(int(row[0]))
            if why:
                return {"reason": why}
            # what the store charges for it (_buy_shop_item), not the table's own number: with "uniform_skin_prices" a
            # skin sold for 5,000 GP cost 40,000 as a gift, and some cost less than in the store (Dec 26)
            price = _price_for(goods, purse, _skin_price(goods, purse, int(row[1])))
            if price is None or int(row[0]) in retired_items():
                return {"reason": "not for sale"}
            return {"price": int(price), "purse": purse, "item": int(row[0])}
    return {"reason": "not for sale"}


def gift_charge(st: dict, goods: int, ticket_price: int | None = None) -> dict:
    """The sender pays for a store gift: {"ok", "reason", "price", "purse", "item"}."""
    offer = gift_offer(goods, ticket_price)
    if offer.get("reason"):
        return {"ok": False, "reason": offer["reason"]}
    if box_price(goods) is not None and not crate_open(st, goods):
        return {"ok": False, "reason": "not for sale"}
    purse, price = offer["purse"], int(offer["price"])
    if int(st.get(purse, 0)) < price:
        return {"ok": False, "reason": purse}
    st[purse] = int(st.get(purse, 0)) - price
    _log(st, f"bought goods {goods} as a gift for {price} {'GP' if purse == 'gp' else 'chips'}")
    return dict(offer, ok=True)


def gift_refund(st: dict, purse: str, price: int, goods: int) -> dict:
    """The gift couldn't be delivered after all: the sender's money back."""
    if purse not in ("gp", "chips"):
        return {"ok": False}
    st[purse] = int(st.get(purse, 0)) + int(price)
    _log(st, f"gift of goods {goods} not delivered: {price} {'GP' if purse == 'gp' else 'chips'} back")
    return {"ok": True}


def gift_deliver(st: dict, goods: int, item, sender: str, now: float | None = None) -> dict:
    """A store gift into the recipient's Storage (source 6, the sender's
    name). An item they already have, or one already waiting there, isn't
    sent again ("owned")."""
    store = st.setdefault("storage", [])
    if item:
        item = int(item)
        if item in owned_for_good(st) or any(int(e.get("item") or 0) == item for e in store):
            return {"ok": False, "reason": "owned"}
    if len(store) >= STORAGE_MAX:
        return {"ok": False, "reason": "full"}
    st["storage_seq"] = int(st.get("storage_seq", 0)) + 1
    entry = {"suid": STORAGE_UID_BASE + st["storage_seq"], "goods": int(goods), "source": SOURCE_PLAYER_GIFT,
             "t": int(now if now is not None else time.time()), "from": str(sender or "")[:GIFT_NAME_CHARS]}
    if item:
        entry["item"] = item
    store.append(entry)
    _log(st, f"gift goods {goods} from {entry['from']} into Storage")
    return {"ok": True, "storage": [entry]}


def season_reward(st: dict, season: int, goods, now: float | None = None, kind: str = "") -> dict:
    """Dec 17: a ranked season's reward (rank_reward.xml: one dog tag by tier) into Storage, once per season.
    goods: one goods, or (ranked_season_rewards) a list of them: the tag, the emblem and the title.
    kind: "clan" = the Clan Match season's reward, once per season apart from the Ranked one."""
    done = st.setdefault("season_rewards", {})
    key = f"{kind}{int(season)}"
    if key in done:
        return {"ok": False, "reason": "already given", "storage": []}
    many = isinstance(goods, (list, tuple))
    put = []
    for g in (goods if many else [goods]):
        e = to_storage(st, int(g), SOURCE_GIFT, now)
        if e is not None:
            put.append(e)
    if not put:
        return {"ok": False, "reason": "storage full or unknown goods", "storage": []}
    done[key] = [int(g) for g in goods] if many else int(goods)
    return {"ok": True, "storage": put}


# Clan Match rewards (Dec 17). The game's Clan Match (mode 35) paid two boxes, game_config.lua:
# clan_match_reward1 = "95543001" (Clan Supply Box) at clan_match_reward_count1 = 3, clan_match_reward2 = "95553001"
# (Clan Rare Supply Box) at clan_match_reward_count2 = 6. The file says "count" only: whether it counts matches
# played or won, and over what period (a day, a week, a season), is NOT in the game data (a guess: matches played,
# per period given by the caller). The two always-on Clan Match challenges (8617 "Clan Match Expert" 20 plays, 8618
# "Clan Match Master" 50) count with action clan_match_join. A clan battle is a custom-room match: no XP, GP or
# other challenges (an earlier decision stays), only these.
CLAN_MATCH_MODE = 35
CLAN_MATCH_BOXES = ((3, 95543001), (6, 95553001))


def clan_match_count(st: dict, period: str) -> int:
    """The clan matches of this period so far (clan_match)."""
    cm = st.get("clan_matches")
    return int(cm.get("count", 0)) if isinstance(cm, dict) and cm.get("period") == str(period) else 0


def clan_match(st: dict, won: bool, period: str, now: float | None = None, challenges: bool = True) -> dict:
    """One finished clan battle for this player: the clan_match_join challenges, and the clan boxes at 3 and 6
    clan matches in the period (each once per period). challenges=False: the boxes alone (a Clan Match the queue
    made, whose own match award counted clan_match_join as mode 35; login_flow clan_queue_progress)."""
    stored0 = {e["suid"] for e in st.get("storage", [])}
    moved = record(st, "clan_match_join", {"mode": CLAN_MATCH_MODE, "won": bool(won)}, now) if challenges else []
    cm = st.get("clan_matches")
    if not isinstance(cm, dict) or cm.get("period") != str(period):
        cm = st["clan_matches"] = {"period": str(period), "count": 0, "boxes": []}
    cm["count"] = int(cm.get("count", 0)) + 1
    for need, goods in CLAN_MATCH_BOXES:
        if cm["count"] >= need and goods not in cm["boxes"]:
            if to_storage(st, goods, SOURCE_CHALLENGE, now) is not None:
                cm["boxes"].append(goods)
                _log(st, f"clan match {cm['count']} ({period}): box {goods} into Storage")
    _log(st, f"clan match: {'won' if won else 'lost'}, {cm['count']} in {period}")
    return {"ok": True, "count": cm["count"], "missions": [list(m) for m in moved if m[4] or m[2]],
            "storage": [e for e in st.get("storage", []) if e["suid"] not in stored0]}


def to_storage(st: dict, goods: int, source: int, now: float | None = None):
    """File one reward goods in Storage. Returns the entry, or None (unknown
    goods: nothing to file)."""
    put = _storable(goods)
    if put is None:
        return None
    store = st.setdefault("storage", [])
    if len(store) >= STORAGE_MAX:
        return None
    st["storage_seq"] = int(st.get("storage_seq", 0)) + 1
    entry = {"suid": STORAGE_UID_BASE + st["storage_seq"], "goods": put[0], "source": int(source),
             "t": int(now if now is not None else time.time())}
    store.append(entry)
    return entry


# Boosts (Oct 27, the owner). The game's own numbers: cashitem_info.xml gives the kind and
# the percent (30% GP, 30% EXP, 100% battle pass points), the goods' period
# (shop_info.xml) how long: 1, 7, 14 or 30 days (the battle pass one, 1 h).
# A boost is switched on from Storage (its Use asks "Do you want to use the
# EXP Bonus?"), the time adds up when another of the same kind is used, and
# the bonus goes on every match until it runs out. st["boosts"]: kind ->
# the unix time it ends.
BOOST_NAMES = {"exp": "EXP", "gp": "GP", "bp": "Battle Pass"}


def activate_boost(st: dict, goods: int, now: float | None = None) -> dict | None:
    """Switch a boost on (or add its time). {"kind", "pct", "seconds", "until"}."""
    row = (data().get("_boost_goods") or {}).get(int(goods))
    if row is None:
        return None
    item, seconds = row
    kind, pct = (data().get("_boost_items") or {}).get(item, (None, 0))
    if kind is None:
        return None
    t = int(now if now is not None else time.time())
    boosts = st.setdefault("boosts", {})
    start = max(t, int(boosts.get(kind) or 0))
    boosts[kind] = start + int(seconds)
    _log(st, f"{pct}% {BOOST_NAMES[kind]} boost on for {seconds // 3600} h")
    return {"kind": kind, "pct": pct, "seconds": int(seconds), "until": boosts[kind]}


def active_boosts(st: dict, now: float | None = None) -> dict:
    """{kind: percent} of the boosts running now."""
    t = now if now is not None else time.time()
    pct = {}
    for item, (kind, p) in (data().get("_boost_items") or {}).items():
        pct.setdefault(kind, p)
    return {k: pct.get(k, 0) for k, until in (st.get("boosts") or {}).items()
            if until and float(until) > t and pct.get(k)}


def give_back_boosts(st: dict, seconds: int, now: float | None = None) -> dict:
    """A match of `seconds` that ended at `now` and gave no XP or GP (a
    custom room's, a test server one: boostclock.py): each boost gets back
    the part of it that ran during the match; one that ran out during it
    runs again for that long. {kind: seconds given back}."""
    t = int(now if now is not None else time.time())
    start = t - max(0, int(seconds))
    added = {}
    boosts = st.get("boosts") or {}
    for kind, until in list(boosts.items()):
        try:
            u = int(float(until))
        except (TypeError, ValueError):
            continue
        ran = min(u, t) - start
        if ran <= 0:
            continue
        boosts[kind] = max(u, t) + ran
        added[kind] = ran
    if added:
        _log(st, "boost time back for a match without XP or GP: " + ", ".join(
            f"{BOOST_NAMES.get(k, k)} {v // 60} min" for k, v in sorted(added.items())))
    return added


def boost_left(st: dict, now: float | None = None) -> dict:
    """{kind: seconds left} of the boosts running now."""
    t = now if now is not None else time.time()
    return {k: int(float(u) - t) for k, u in (st.get("boosts") or {}).items() if u and float(u) > t}


_REVIVAL_SKINS: dict = {"key": None, "set": frozenset()}


def revival_skins() -> frozenset:
    """The revival's own skins: the Revival camos, Diamond and Deep Space (progression_data)."""
    d = data()
    if _REVIVAL_SKINS["key"] is not d:
        items = set()
        for k in ("revival_camos", "revival_diamond", "revival_deepspace", "revival_attach_camos"):
            items.update(int(i) for i in (d.get(k) or {}).get("items") or [])
        _REVIVAL_SKINS.update(key=d, set=frozenset(items))
    return _REVIVAL_SKINS["set"]


REVIVAL_DIAMOND_GRADE, REVIVAL_DEEPSPACE_GRADE = 4, 5
_REVIVAL_GRADES: dict = {"key": None, "map": {}}


def revival_grade(item: int):
    """The skin grade of a revival skin (1 green ... 5 purple), or None."""
    d = data()
    if _REVIVAL_GRADES["key"] is not d:
        m = {}
        rc = d.get("revival_camos") or {}
        grade = rc.get("grade") or {}
        for key, items in (rc.get("by_camo") or {}).items():
            for i in items:
                m[int(i)] = int(grade.get(key, 0))
        ac = d.get("revival_attach_camos") or {}       # (Dec 2) the Revival camos on attachments, the same grades
        for key, items in (ac.get("by_camo") or {}).items():
            for i in items:
                m[int(i)] = int((ac.get("grade") or {}).get(key, 0))
        for i in (d.get("revival_diamond") or {}).get("items") or []:
            m[int(i)] = REVIVAL_DIAMOND_GRADE
        for i in (d.get("revival_deepspace") or {}).get("items") or []:
            m[int(i)] = REVIVAL_DEEPSPACE_GRADE
        _REVIVAL_GRADES.update(key=d, map=m)
    return _REVIVAL_GRADES["map"].get(int(item))


def skin_wexp_bonus(item) -> int:
    """A weapon skin's weapon EXP bonus in percent (item_list.xml
    item_effect: rare skins 15, epic 20, legendary 30), 0 for none.
    Nov 29, the owner's report: a revival skin
    (revival_skins) gets settings "revival_wexp_bonus" if that is more."""
    try:
        own = int((data().get("_skin_wexp") or {}).get(int(item), 0))
        if int(item) not in revival_skins():
            return own
        tiers = settings().get("revival_wexp_tiers") or {}
        if isinstance(tiers, dict) and tiers:
            extra = int(tiers.get(str(revival_grade(item)), 0) or 0)
        else:
            extra = int(settings().get("revival_wexp_bonus") or 0)
        return max(own, extra)
    except (TypeError, ValueError):
        return 0


def receive(st: dict, suid: int, rng=None, choice: int | None = None) -> dict:
    """Take one entry out of Storage and pay it out. {"ok", "got"}; a random
    box is opened: {"ok", "got", "box": {"goods", "grade"}} (the drop). For
    a selection box, choice is what the player picked in its "Choose 1
    reward" popup."""
    store = st.setdefault("storage", [])
    for i, e in enumerate(store):
        if int(e.get("suid", -1)) == int(suid):
            if is_ticket(e.get("goods")):
                # a Change Call Sign is used with the new name, not received
                return {"ok": False, "got": {}, "reason": "ticket"}
            del store[i]
            goods = int(e["goods"])
            if is_box(goods):
                return open_box(st, goods, rng, choice)
            if is_package(goods):
                return open_package(st, goods)
            if int(goods) in (data().get("_boost_goods") or {}):
                b = activate_boost(st, goods, now=None)
                return {"ok": True, "got": {}, "boost": b}
            if e.get("item") and timed_goods(goods) is not None:
                # a login calendar day's timed goods with "timed_items" on: for its time, as the game gave it
                got = grant_timed(st, goods)
                _log(st, f"received {goods} from Storage (timed)")
                return {"ok": True, "got": got}
            if e.get("item"):
                # a daily login calendar day whose goods is timed: the item, for good
                item = int(e["item"])
                if item not in st.setdefault("owned", []):
                    st["owned"].append(item)
                _log(st, f"received {goods} from Storage (item {item})")
                return {"ok": True, "got": {"item": item}}
            got = grant_goods(st, goods, "storage")
            _log(st, f"received {goods} from Storage")
            return {"ok": True, "got": got}
    return {"ok": False, "got": {}}


def is_select_box(goods: int) -> bool:
    """A selection box ("B Level Primary Box", "Cartoon Prim Wpn Select
    Box": item_list.xml index_name "...선택 상자"): the game shows its
    contents and the player picks one. The random boxes are goods of kind
    "box"; these two are kind "item"."""
    own = original_boxes()
    if str(goods) in (own.get("boxes") or {}):
        return int(goods) in own["choice"]
    g = (data().get("goods") or {}).get(str(goods)) or {}
    return is_box(goods) and g.get("kind") != "box"


def _picked_row(table: list, choice) -> list | None:
    """The row the player picked: the client sends the drop's goods index
    (or, to be safe, its item index)."""
    if not choice:
        return None
    for row in table:
        if int(row[0]) == int(choice) or (row[3] == "item" and int(row[4]) == int(choice)):
            return row
    return None


def _box_gp(st: dict, goods: int, table: list, s: dict, why: str) -> dict:
    """A box that would only give something the player has pays its GP."""
    gp = int(s["box_gp"].get(str(goods), s["default_box_gp"]))
    gg = data().get("gp_goods", {}).get(str(gp))
    st["gp"] = int(st.get("gp", 0)) + gp
    _log(st, f"opened box {goods}: {why}, {gp} GP")
    return {"ok": True, "got": {"gp": gp},
            "box": {"goods": int(gg) if gg else int(table[0][0]), "grade": 0}}


BOX_POOL_PATH = os.path.join(HERE, "box_pool.json")
_BOX_POOL: dict = {}


def box_pool() -> tuple:
    """(box goods, [(item, goods shown), ...]) from box_pool.json."""
    try:
        stamp = os.path.getmtime(BOX_POOL_PATH)
    except OSError:
        return frozenset(), []
    if _BOX_POOL.get("stamp") != stamp:
        try:
            with open(BOX_POOL_PATH, encoding="utf-8") as fh:
                doc = json.load(fh)
            boxes = frozenset(int(g) for g in doc.get("boxes", []))
            items = [(int(r[0]), int(r[1])) for r in doc.get("items", []) if r and r[1]]
        except (OSError, ValueError, TypeError, IndexError):
            boxes, items = frozenset(), []
        _BOX_POOL.update(stamp=stamp, boxes=boxes, items=items)
    return _BOX_POOL["boxes"], _BOX_POOL["items"]


def _pool_item(st: dict, goods: int, have: set, s: dict, rng=None):
    """An emptied pool box: one hard-to-get item the player lacks, or
    None (pool off, not a pool box, or nothing left in it either)."""
    import random
    if not s.get("box_pool"):
        return None
    boxes, items = box_pool()
    if int(goods) not in boxes:
        return None
    left = [(it, g) for it, g in items if it not in have and it not in NO_DROP_ITEMS]
    if not left:
        return None
    item, shown = (rng or random).choice(left)
    st.setdefault("owned", []).append(item)
    info = _skin_of(item)
    _log(st, f"opened box {goods}: nothing new, pool item {item}")
    return {"ok": True, "got": {"item": item}, "box": {"goods": shown, "grade": int(info[0]) if info else 0}}


def _lacking_items(goods, have: set) -> list:
    """The item rows of a box the player could still get (not owned, not hidden, not waiting on a launcher)."""
    pending = frozenset() if settings().get("box_pending_goods") else pending_goods()
    gone = out_of_boxes()
    return [r for r in with_skin_adds(goods, (data().get("boxes") or {}).get(str(goods))) or []
            if r[3] == "item" and int(r[4]) not in have and int(r[4]) not in NO_DROP_ITEMS and int(r[4]) not in gone
            and int(r[0]) not in pending]


def pending_goods() -> frozenset:
    """Box rows' goods that only a launcher newer than the public one knows (progression_data "box_pending_goods",
    from tools/box_condition_adds.json, Nov 30): no random draw pays them out before "box_pending_goods" is on."""
    return frozenset(int(g) for g in data().get("box_pending_goods") or [])


def _swap_box(st: dict, goods: int, have: set, s: dict, rng=None):
    """A box with nothing new left: another store box holding an item the player lacks, no dearer in the same
    currency, filed in Storage and shown as the drop; or None (off, or no such box)."""
    import random
    if not s.get("box_swap"):
        return None
    shop = data().get("box_shop") or {}
    mine = shop.get(str(goods))
    if not mine:
        return None
    price, cur = int(mine[0]), mine[1]
    options = sorted(g for g, (p, c) in shop.items()
                     if g != str(goods) and c == cur and int(p) <= price and not is_select_box(int(g))
                     and crate_open(st, int(g)) and _lacking_items(g, have))
    if not options:
        return None
    pick = int((rng or random).choice(options))
    entry = to_storage(st, pick, 0)
    if entry is None:
        return None
    _log(st, f"opened box {goods}: nothing new, another box {pick}")
    return {"ok": True, "got": {"box": pick}, "box": {"goods": pick, "grade": 0}, "storage": [entry]}


def box_weights(table: list, s: dict | None = None) -> list:
    """Each drop's weight in a roll: random_box_info.xml's, times
    rare_drop_boost for a skin of rare_drop_grade or up."""
    s = s or settings()
    boost, grade_min = float(s.get("rare_drop_boost") or 1), int(s.get("rare_drop_grade") or 99)
    out = []
    for row in table:
        w = float(row[1])
        info = _skin_of(row[4]) if row[3] == "item" else None
        if info and info[0] >= grade_min:
            w *= boost
        out.append(w)
    return out


NO_DROP_ITEMS: frozenset = frozenset()     # set by login_flow (its LOCKED_ITEMS)


def open_box(st: dict, goods: int, rng=None, choice: int | None = None) -> dict:
    """Roll a random box (random_box_info.xml weights; rentals left out) and
    pay the drop out: GP, chips or an item kept for good. A selection box
    pays out what the player picked (Oct 25: they picked the Blue ACR
    and got a random Desert MSBS)."""
    import random
    table = _box_table(goods)       # with "timed_items": its rental rows too (kind "timed")
    # (Dec 2) the Revival Crate with the Revival camos on attachments too (tools/patch_revival_attach_camos.py: the
    # same tiers shared out over the gun and attachment camos), once the launcher that has them is out
    ac = data().get("revival_attach_camos") or {}
    if ac.get("crate_rows") and int(goods) == int(ac.get("crate") or 0) and attach_camos_on(st):
        table = ac["crate_rows"]
    if int(goods) == int((data().get("revival_camos") or {}).get("crate") or 0):
        table = community_crate(table)
    table = box_rows_out(table)
    # items the game hides (login_flow.LOCKED_ITEMS: the rental-only
    # backpack 15136 was 0.9% of the Cool Luxury Box, paid in chips, and
    # then hidden from the inventory and dropped from loadouts; Nov 1 review
    # of 1e8f17b0) are never drawn
    hidden = NO_DROP_ITEMS - box_only_items()       # ("original_boxes": what the game's own table has is given)
    table = [row for row in table if not (row[3] == "item" and int(row[4]) in hidden)]
    if not table:
        return {"ok": False, "got": {}}
    s = settings()
    if s["skin_rarity_rules"] and int(goods) == int(s["legendary_box"]):
        # the top-grade skins no box had, now that the store doesn't sell them
        seen = {int(r[4]) for r in table if r[3] == "item"}
        extra = []
        for g, item in data().get("legendary_pool") or []:
            if int(item) not in seen:
                seen.add(int(item))
                extra.append([int(g), int(s["legendary_weight"]), 0, "item", int(item), 1])
        table = list(table) + extra
    picked = _picked_row(table, choice) if is_select_box(goods) else None
    # rows whose goods only a newer launcher knows (tools/box_condition_adds.json) are drawn only once that launcher
    # is out ("box_pending_goods" on); a pick of one is fine (an older launcher doesn't list it to pick)
    if not s.get("box_pending_goods") and not s.get("original_boxes"):
        pending = pending_goods()
        if pending:
            table = [row for row in table if int(row[0]) not in pending] or table
    # a test account that owns everything (unlock_all_accounts) rolls the
    # whole case: with the no-duplicates rule every case paid it GP (Oct 27,
    # the owner's Try Again test: 13 cases, 13 x 5,000 GP)
    dedupe = bool(s.get("no_duplicates")) and not everything_unlocked(st)
    if picked is not None:
        drop, _w, grade, kind, item, amount = picked
        if kind == "timed":
            got = grant_timed(st, int(drop))
            _log(st, f"opened selection box {goods}: picked {drop} (timed)")
            return {"ok": True, "got": got, "box": {"goods": int(drop), "grade": int(grade)}}
        if kind == "item":
            if dedupe and int(item) in owned_for_good(st):
                return _box_gp(st, goods, table, s, "picked an item they have")
            if int(item) not in st.setdefault("owned", []):
                st["owned"].append(int(item))
            _log(st, f"opened selection box {goods}: picked {drop}")
            return {"ok": True, "got": {"item": int(item)}, "box": {"goods": int(drop), "grade": int(grade)}}
    if dedupe:
        # Oct 25 vote: no duplicate drops. Items the player has are left
        # out of the draw; a box with nothing new left pays its GP instead.
        have = owned_for_good(st)
        if s.get("box_skin_is_gun", 1):
            # a skin of a gun counts as the gun: the box draws something else
            have = have | skin_gun_bases(have)
        fresh = [row for row in table if row[3] != "item" or int(row[4]) not in have]
        # (Nov 29, a player's report: a
        # box of only GP / chips has no items to run out of, so it is never swapped for another box)
        if not fresh or (s.get("box_swap") and not any(row[3] == "item" for row in fresh)
                         and any(row[3] == "item" for row in table)):
            pooled = _pool_item(st, goods, have, s, rng)
            if pooled is not None:
                return pooled
            swapped = _swap_box(st, goods, have, s, rng)
            if swapped is not None:
                return swapped
            if not fresh:
                return _box_gp(st, goods, table, s, "nothing new")
        pity = int(s.get("box_pity") or 0)
        misses = int((st.get("box_pity") or {}).get(str(goods), 0))
        if pity > 0 and misses >= pity - 1:
            # a gun skin the player lacks (Nov 29: the Supply Box is 91% costumes, attachments and such, so
            # counting any item, pity never came); any lacking item once no skin is left
            items = [row for row in fresh if row[3] == "item"]
            skins = [row for row in items if _skin_of(row[4])]
            if skins and s.get("box_pity_best"):
                top = max(_skin_of(row[4])[0] for row in skins)
                skins = [row for row in skins if _skin_of(row[4])[0] == top]
            fresh = skins or items or fresh
        elif s.get("box_gp_last"):
            items = [row for row in fresh if row[3] == "item"]
            fresh = items or fresh
        table = fresh
    weights = box_weights(table, s)
    r = (rng or random).random() * sum(weights)
    for row, w in zip(table, weights):
        r -= w
        if r < 0:
            break
    drop, _w, grade, kind, item, amount = row
    if kind == "gp":
        st["gp"] = int(st.get("gp", 0)) + int(amount)
        got = {"gp": int(amount)}
    elif kind == "chip":
        st["chips"] = int(st.get("chips", 0)) + int(amount)
        got = {"chips": int(amount)}
    elif kind == "timed":
        got = grant_timed(st, int(drop))
    elif kind == "boost":
        got = {"boost": activate_boost(st, int(drop))}      # its time starts (or grows) at once, as from Storage
    else:
        got = {"item": int(item)}
        if int(item) not in st.setdefault("owned", []):
            st["owned"].append(int(item))
    if dedupe and int(s.get("box_pity") or 0) > 0:
        counts = st.setdefault("box_pity", {})
        if kind == "item" and _skin_of(item):
            counts.pop(str(goods), None)
        else:
            counts[str(goods)] = int(counts.get(str(goods), 0)) + 1
    _log(st, f"opened box {goods}: {drop}")
    out = {"ok": True, "got": got, "box": {"goods": int(drop), "grade": int(grade)}}
    if kind == "boost" and got["boost"]:
        out["boost"] = got["boost"]         # (its line and icon, as when one is used from Storage)
    return out


# ---------------------------------------------------------------- XP, GP, levels
def match_reward(mode: int, score: int, won: bool) -> tuple[int, int]:
    """XP and GP for one match: the game's per-mode numbers
    (gamemode_info.xml: score x exp_value x exp_multiply + win/lose bonus;
    the same for GP with gamemoney_value)."""
    m = data().get("modes", {}).get(str(_paid_as(mode))) or data().get("modes", {}).get("1") or {}
    s = settings()
    score = max(0, int(score))
    xp = score * m.get("exp_value", 0.5) * m.get("exp_mul", 1.0) + (m.get("exp_win", 0) if won else m.get("exp_lose", 0))
    gp = score * m.get("gp_value", 0.9) * m.get("gp_mul", 1.0) + (m.get("gp_win", 0) if won else m.get("gp_lose", 0))
    return int(round(xp * float(s["xp_rate"]))), int(round(gp * float(s["gp_rate"])))


def add_xp(st: dict, xp: int) -> list:
    """Add XP; file the reward of every level reached in Storage. Returns
    [{"level", "suid", "goods"}]."""
    st["xp"] = int(st.get("xp", 0)) + max(0, int(xp))
    lv = level_for(st["xp"])
    paid = int(st.get("paid_level", 1))
    given = []
    rewards = data().get("_level_rewards", {})
    for level in range(paid + 1, lv + 1):
        for goods in (rewards.get(level, []) or []) + battle_pass_rewards(st):
            e = to_storage(st, goods, SOURCE_LEVEL)
            if e is not None:
                given.append({"level": level, "suid": e["suid"], "goods": e["goods"]})
        _log(st, f"reached level {level}")
    st["paid_level"] = max(paid, lv)
    return given


def battle_pass_rewards(st: dict) -> list:
    """The next old battle pass rewards for one level reached (Oct 25 vote:
    old battle pass skins back, with no time limit): the operations' step
    rewards in order, skipping items the player has. Moves the player's
    place in the list ("bp_next")."""
    ops = data().get("operation_rewards") or []
    want = int(settings().get("battle_pass_per_level", 0))
    if not ops or want <= 0:
        return []
    goods_info = data().get("goods", {})
    have = None
    out = []
    i = int(st.get("bp_next", 0))
    while i < len(ops) and len(out) < want:
        g = int(ops[i])
        i += 1
        info = goods_info.get(str(g)) or {}
        if info.get("kind") == "item":
            if have is None:
                have = owned_items(st)
            if int(info.get("item", 0)) in have:
                continue
        out.append(g)
    st["bp_next"] = i
    return out


def wallet(st: dict) -> dict:
    lv = level_for(int(st.get("xp", 0)))
    return {"level": lv, "display_level": lv, "xp": int(st.get("xp", 0)),
            "gp": int(st.get("gp", 0)), "chips": int(st.get("chips", 0)),
            "cash": int(st.get("chips", 0)) if settings()["cash_is_chips"] else 0}


# ---------------------------------------------------------------- Funding Boxes
# The store's supply box panel (client SetSupplyBoxList 0x140210780). The
# server lists the boxes (PlayerItemInfo 19 07, each with its cooldown) and
# their time left (19 08); a claim (19 0c <id>) files the box in Storage
# and its timer starts again (19 09). A box filed with Storage source 45 is
# opened by the game at once (0x1402110c0).
FUNDING_SOURCE = 45
FUNDING_GP_ID, FUNDING_CHIP_ID = 1, 2


def funding_boxes() -> list:
    """[(panel id, box goods, cooldown seconds)] of the boxes on offer."""
    s = settings()
    if not s["funding_boxes"]:
        return []
    out = []
    for bid, box, days in ((FUNDING_GP_ID, s["funding_gp_box"], s["funding_gp_days"]),
                           (FUNDING_CHIP_ID, s["funding_chip_box"], s["funding_chip_days"])):
        if int(days) > 0 and int(box) > 0:
            out.append((bid, int(box), int(days) * 86400))
    return out


def _funding_last(st: dict, box: int):
    v = (st.get("funding") or {}).get(str(int(box)))
    if v is None:
        return None
    v = float(v)
    return v * 86400 if v < 10 ** 6 else v      # Oct 26 the value was a day number


def funding_left(st: dict, now: float | None = None) -> dict:
    """{panel id: seconds until it can be claimed (0: now)}."""
    t = now if now is not None else time.time()
    out = {}
    for bid, box, every in funding_boxes():
        last = _funding_last(st, box)
        out[bid] = 0 if last is None else max(0, int(last + every - t))
    return out


# ---------------------------------------------------------------- daily login calendar
# The game's "Login Rewards" popup (popup_attendance) draws the 28 days of
# connection_reward.xml (connection_type 0) itself and stamps days 1..count;
# the server only tells it the count (EventInfo 6e 00, login_flow) and files
# the day's reward in Storage, source 14 ("Reward for Daily Login"). Nothing
# is claimed from the client: the first lobby of a new day (UTC) takes the
# next day, missed days don't matter, and after day 28 it starts over.
LOGIN_CALENDAR_OFFICIAL = [  # connection_reward.xml connection_type 0, days 1-28
    95443001, 90013010, 327742001, 90013015, 94142002, 90013010, 93863001,
    95443001, 90013015, 329682001, 90013010, 94112002, 90013015, 244001,
    95443001, 105332001, 327612001, 90013010, 94142002, 90013015, 93863001,
    95443001, 90013010, 323552001, 90013015, 94112002, 90013010, 95333001]
# An earlier decision's proposal (a player's idea), waiting on the owner's choice: GP
# days 1,000 -> 2,500 and 1,500 -> 3,000; days 1/8/15/22 5,000 GP (was a
# Bullet Choice Box, given as GP); days 14 and 21 a Halloween Box (were the
# Charm Slot Ticket everyone has and a second Superior Supply Box). Boosts,
# the 7-day skins, the emote, day 7 and day 28 unchanged. Off unless
# "login_calendar": "d56" in match settings (it was switched on by mistake
# 11:55-12:5x UTC Nov 2, read as decided); the popup would need a launcher
# patch of connection_reward.xml (make_client_patches.login_calendar).
GP_2500, GP_3000, GP_5000, HALLOWEEN_BOX = 90013025, 90013030, 90013050, 95853001
LOGIN_CALENDAR_D56 = [
    GP_5000, GP_2500, 327742001, GP_3000, 94142002, GP_2500, 93863001,
    GP_5000, GP_3000, 329682001, GP_2500, 94112002, GP_3000, HALLOWEEN_BOX,
    GP_5000, 105332001, 327612001, GP_2500, 94142002, GP_3000, HALLOWEEN_BOX,
    GP_5000, GP_2500, 323552001, GP_3000, 94112002, GP_2500, 95333001]
# the owner's pick (Nov 2): the GP days of an earlier decision's table,
# and every other day a box, drawn from LOGIN_BOX_POOL at the start of each
# 28-day cycle (the same draw for everyone that cycle; boosts, skins and the
# emote are boxes now too). The popup shows BOX_SHOWN on a box day (a
# launcher patch of connection_reward.xml); the box that lands in Storage is
# the draw. "login_calendar": "boxes" in match settings.
BOX_DAY = None
LOGIN_CALENDAR_BOXES = [g if g in (GP_2500, GP_3000, GP_5000) else BOX_DAY for g in LOGIN_CALENDAR_D56]
# Nov 9 (a player's report: day 10 showed a Community
# Box and a Superior Supply Box came): the popup shows the game's own Lucky
# Box ("Only one of these items will be randomly delivered."; item 9315, an
# icon of its own, never sold or given) on a box day from a newer launcher.
BOX_SHOWN = 93153001                 # Lucky Box: what the popup shows on a box day
LOGIN_BOX_POOL = (
    93853001, 93863001, 93873001, 93393001, 93903001, 95123001, 95253001, 95293001, 95333001,
    95563001, 95573001, 95673001, 95693001, 95723001, 95823001, 95853001, 95913001, 95943001,
    95983001, 96073001, 91673001, 91693001, 91703001, 95323001, 95663001)
LOGIN_CYCLE_START = _dt.date(2026, 11, 2)      # cycle 0's first day (a Monday)
# Boxes taken out of the pool, from the cycle given on (that cycle's draw is
# made without them; earlier cycles keep theirs, so the running cycle doesn't
# change under the players). Nov 18, the owner: the Costume Box (95333001) always pays 5,000 GP, since every
# costume is a free item; it was cycle 1's day 17.
LOGIN_BOX_DROPPED = {95333001: 1}


def login_box_pool(cycle: int) -> list:
    """The boxes a cycle draws from (LOGIN_BOX_POOL less LOGIN_BOX_DROPPED)."""
    return sorted(b for b in LOGIN_BOX_POOL if int(cycle) < LOGIN_BOX_DROPPED.get(b, 1 << 30))


def login_cycle(now: float | None = None) -> int:
    day = _dt.datetime.fromtimestamp(now if now is not None else time.time(), _dt.timezone.utc).date()
    return (day - LOGIN_CYCLE_START).days // 28


def login_cycle_boxes(cycle: int) -> dict:
    """{calendar day: box goods} for one 28-day cycle: no box twice in a
    cycle, the same for everyone (seeded by the cycle)."""
    import random
    days = [i + 1 for i, g in enumerate(LOGIN_CALENDAR_BOXES) if g is BOX_DAY]
    picks = random.Random(f"ironsight-login-calendar-{int(cycle)}").sample(login_box_pool(cycle), len(days))
    return dict(zip(days, picks))


# A player's 7-day calendar (Nov 28 suggestion; the owner's pick on the board, Nov 29: "seven"), four times over the
# popup's 28 days: day 1 a 30% GP Boost (1 day), 2 2,500 GP, 3 a Mystery Box, 4 a 30% EXP Boost, 5 5,000 GP,
# 6 a Mystery Box, 7 a Lucky Box (one of the Flip Box, Special Weapon Box and Special Knife Supply Box). The
# Mystery Boxes are drawn per 28-day cycle from TESTER7_BOXES (their list; there is no single Honey Badger Box to
# sell, only its 10+1 pack, so it is out), no box twice in a cycle; each week's Lucky Box from LUCKY_BOXES; the
# same for everyone. The popup (a launcher patch: make_client_patches.LOGIN_CALENDAR_TESTER7_SHOWN) shows the
# Lucky Box item on a Mystery Box day and the Collection Box on day 7, as a player drew it.
# "login_calendar": "tester7" in match settings.
LUCKY_DAY = "lucky"
GP_BOOST_1D, EXP_BOOST_1D = 94112002, 94142002
TESTER7_WEEK = [GP_BOOST_1D, GP_2500, BOX_DAY, EXP_BOOST_1D, GP_5000, BOX_DAY, LUCKY_DAY]
LOGIN_CALENDAR_TESTER7 = TESTER7_WEEK * 4
TESTER7_BOXES = (92813001, 93873001, 95123001, 95253001, 95293001, 95563001, 95573001, 95673001, 95723001,
                95823001, 95853001, 95983001, 96073001)
# Dec 1 (a player: the Community Box on day 7 / in the Lucky Box pool; the owner): + the Community Box
LUCKY_BOXES = (93203001, 93393001, 93903001, 95293001)   # Flip Box, Special Weapon Box, Special Knife Supply Box, Community Box
TESTER7_LUCKY_SHOWN = 93873001                     # the Collection Box, on the popup's day 7


def login_cycle_tester7(cycle: int) -> dict:
    """{calendar day: goods} for the box and Lucky days of one 28-day cycle of a player's calendar."""
    import random
    rng = random.Random(f"ironsight-login-tester7-{int(cycle)}")
    pool = sorted(b for b in TESTER7_BOXES if int(cycle) < LOGIN_BOX_DROPPED.get(b, 1 << 30))
    box_days = [i + 1 for i, g in enumerate(LOGIN_CALENDAR_TESTER7) if g is BOX_DAY]
    out = dict(zip(box_days, rng.sample(pool, len(box_days))))
    for i, g in enumerate(LOGIN_CALENDAR_TESTER7):
        if g == LUCKY_DAY:
            out[i + 1] = rng.choice(LUCKY_BOXES)
    return out


def login_calendar(now: float | None = None) -> list:
    """The 28 days' goods: the game's own, an earlier decision's table with
    "login_calendar": "d56", with "boxes" its GP days and this cycle's
    boxes, with "tester7" a player's 7-day calendar four times."""
    mode = settings().get("login_calendar")
    if mode == "tester7":
        picks = login_cycle_tester7(login_cycle(now))
        return [picks[i + 1] if (g is BOX_DAY or g == LUCKY_DAY) else g for i, g in enumerate(LOGIN_CALENDAR_TESTER7)]
    if mode == "boxes":
        boxes = login_cycle_boxes(login_cycle(now))
        return [g if g is not BOX_DAY else boxes[i + 1] for i, g in enumerate(LOGIN_CALENDAR_BOXES)]
    return LOGIN_CALENDAR_D56 if mode == "d56" else LOGIN_CALENDAR_OFFICIAL
SOURCE_DAILY_LOGIN = 14
# its 7-day skins and emote: everything here is kept for good, so the item
# itself (the calendar shows the 7-day goods)
LOGIN_TIMED_ITEMS = {327742001: 32774, 329682001: 32968, 105332001: 10533,
                     327612001: 32761, 323552001: 32355}
# the 1-day ammo choice box: GP instead
LOGIN_AS_GP = {95443001}       # the calendar's 1-day EXP / GP boosts are boosts again (Oct 27)


def login_day(st: dict, now: float | None = None) -> dict:
    """The day's login reward: {"days": days stamped (0-28), "new": a day
    was just claimed, "storage": its Storage entry or None}."""
    pass_cosmetics_due(st, now)
    if not free_bullets():
        for goods in STARTER_TIMED_GOODS:           # an account from before "bullets_free" 0: its starter bullets' week
            item = (timed_goods(goods) or (0,))[0]
            if item in FREE_BULLETS and item in (st.get("owned") or []):
                st["owned"].remove(item)
                grant_timed(st, goods, now)
    expired = expire_timed(st, now) if timed_on() else []      # sign-in: ended rentals off the list
    if expired:
        st.setdefault("timed_ended", []).extend(expired)
        del st["timed_ended"][:-50]
    lg = st.setdefault("login", {"day": None, "days": 0})
    if not settings().get("login_rewards"):
        return {"days": int(lg.get("days", 0)), "new": False, "storage": None, "off": True}
    today = _today(now)
    if lg.get("day") == today:
        return {"days": int(lg.get("days", 0)), "new": False, "storage": None}
    cal = login_calendar(now)
    days = int(lg.get("days", 0))
    days = days + 1 if 0 <= days < len(cal) else 1
    goods = cal[days - 1]
    entry = None
    if goods in LOGIN_TIMED_ITEMS:
        store = st.setdefault("storage", [])
        if len(store) < STORAGE_MAX:
            st["storage_seq"] = int(st.get("storage_seq", 0)) + 1
            entry = {"suid": STORAGE_UID_BASE + st["storage_seq"], "goods": goods, "source": SOURCE_DAILY_LOGIN,
                     "t": int(now if now is not None else time.time()), "item": LOGIN_TIMED_ITEMS[goods]}
            store.append(entry)
    else:
        as_gp = goods in LOGIN_AS_GP and str(goods) not in (original_boxes().get("boxes") or {})
        if as_gp or _storable(goods) is None:
            goods = int((data().get("gp_goods") or {}).get(str(int(settings()["pass_filler_gp"])), 0))
        if goods:
            entry = to_storage(st, goods, SOURCE_DAILY_LOGIN, now)
    lg["day"], lg["days"] = today, days
    _log(st, f"daily login day {days}: {cal[days - 1]}" + (f" (filed {entry['goods']})" if entry else ""))
    return {"days": days, "new": True, "storage": entry}


# ---------------------------------------------------------------- play time rewards
# Oct 28, the owner: a report (one login calendar for now).
# The game's playtime_reward.xml has the steps, for normal players
# (connection_type 0; 1 is the PC bang set): every day 30, 60, 90 and 120
# minutes, every week 180 to 420, every month 600 to 1,800. Its rewards are
# all 0 (the official server picked them) and the game has no screen for
# them: they came straight into Storage, labelled "Time spent in game
# (daily)", "(weekly)" and "(monthly)" (sources 17, 18, 19 in the Storage
# label switch, ironsight.exe 0x140206560). As the game's own tip says
# (dailyt0003), "Only 2 hours per day are counted towards play time
# events". The time of each finished match counts (AFK players are taken
# out of the match). Days, weeks (ISO) and months are UTC.
PLAYTIME_SOURCES = {"day": 17, "week": 18, "month": 19}
PLAYTIME_DAY_CAP = 2 * 3600
PLAYTIME_NAMES = {"day": "today", "week": "this week", "month": "this month"}


def _month(now: float | None = None) -> str:
    return _dt.datetime.fromtimestamp(now if now is not None else time.time(), _dt.timezone.utc).strftime("%Y-%m")


def _playtime_goods(kind: str, value) -> int:
    if kind == "gp":
        return int((data().get("gp_goods") or {}).get(str(int(value)), 0))
    return int(value)


WEEKDAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")


def playtime_day_rate(now: float | None = None) -> int:
    """How many times today's (UTC) day steps pay: settings "playtime_weekday_rate" for this weekday, else 1."""
    rates = settings().get("playtime_weekday_rate") or {}
    day = WEEKDAYS[_dt.datetime.fromtimestamp(now if now is not None else time.time(), _dt.timezone.utc).weekday()]
    try:
        return max(1, min(int(rates.get(day, 1)), 5))
    except (TypeError, ValueError, AttributeError):
        return 1


def playtime_state(st: dict, now: float | None = None) -> dict:
    """st["playtime"] with this day's, week's and month's counters (a new
    period starts from 0)."""
    pt = st.setdefault("playtime", {})
    for k, key in (("day", _today(now)), ("week", _week(now)), ("month", _month(now))):
        if pt.get(k) != key:
            pt[k], pt[k + "_s"], pt[k + "_paid"] = key, 0, []
    return pt


def add_playtime(st: dict, seconds, now: float | None = None) -> list:
    """Count a match's time and file the play time rewards it reaches.
    Returns [{"period", "minutes", "goods", "suid"}] for the new ones. A
    reward that doesn't fit in a full Storage waits for the next match."""
    s = settings()
    if not s.get("playtime_rewards"):
        return []
    pt = playtime_state(st, now)
    try:
        add = max(0, min(int(seconds), MAX_MATCH_SECONDS))
    except (TypeError, ValueError):
        return []
    add = min(add, max(0, PLAYTIME_DAY_CAP - int(pt["day_s"])))
    steps = s.get("playtime_steps") or DEFAULTS["playtime_steps"]
    out = []
    for k in ("day", "week", "month"):
        pt[k + "_s"] = int(pt[k + "_s"]) + add
        seen: dict = {}
        for step in steps.get(k) or []:
            try:
                minutes, kind, value = int(step[0]), str(step[1]), step[2]
            except (TypeError, ValueError, IndexError):
                continue
            # a second reward at the same time (the month's 25 h: a box and GP) is kept as paid under "1500#1"
            n = seen[minutes] = seen.get(minutes, -1) + 1
            key = minutes if n == 0 else f"{minutes}#{n}"
            if key in pt[k + "_paid"] or pt[k + "_s"] < minutes * 60:
                continue
            goods = _playtime_goods(kind, value)
            if not goods:
                continue
            times = playtime_day_rate(now) if k == "day" else 1
            if len(st.get("storage") or []) + times > STORAGE_MAX:
                continue                      # Storage full: the next match files it (all of it)
            filed = [to_storage(st, goods, PLAYTIME_SOURCES[k], now) for _ in range(times)]
            filed = [e for e in filed if e is not None]
            if not filed:
                continue
            pt[k + "_paid"].append(key)
            for e in filed:
                out.append({"period": k, "minutes": minutes, "goods": e["goods"], "suid": e["suid"]})
            _log(st, f"play time {k} {minutes} min: {filed[0]['goods']}" + (f" x{len(filed)}" if len(filed) > 1 else ""))
    return out


def playtime_lines(paid: list) -> list[str]:
    """What the player is told about the rewards add_playtime filed."""
    out = []
    goods = data().get("goods") or {}
    for r in paid or []:
        g = goods.get(str(r.get("goods"))) or {}
        what = (f"{int(g.get('amount', 0)):,} GP" if g.get("kind") == "gp"
                else g.get("name") or "a reward")
        m = int(r.get("minutes", 0))
        played = f"{m // 60} hours" if m % 60 == 0 and m >= 120 else (f"{m // 60} hour" if m == 60 else f"{m} minutes")
        out.append(f"Play time: {played} {PLAYTIME_NAMES.get(r.get('period'), '')}. "
                   f"Your reward ({what}) is in Storage.")
    return out


def claim_funding(st: dict, bid: int, now: float | None = None) -> tuple:
    """Claim a supply box: (ok, why, Storage entry)."""
    t = now if now is not None else time.time()
    row = next((r for r in funding_boxes() if r[0] == int(bid)), None)
    if row is None:
        return False, "no such box", None
    if funding_left(st, t).get(int(bid), 0) > 0:
        return False, "wait", None
    e = to_storage(st, row[1], FUNDING_SOURCE, t)
    if e is None:
        return False, "storage full", None
    st.setdefault("funding", {})[str(row[1])] = int(t)
    _log(st, f"claimed funding box {row[1]}")
    return True, "", e


# ---------------------------------------------------------------- Daily Store
# The store's Daily Store (client 0x14020f510): two goods at a time, its own
# for each player, from daily_shop_info.xml by weight; a new pair every day
# (UTC midnight) and on Refresh (OnClickDailyGoodsRequestBtn_: needs 10
# chips, ExtLobbyPacket 70 10). Bought with 58 0b <goods>.
DAILY_STORE_SIZE = 2


def _daily_price(wcoin: int) -> int:
    """Chips for a Daily Store goods: its W-coin price / 100, then the
    store-wide chip price cut (progression_data chip_price_rate, 0.75 since
    Oct 26), halves up."""
    rate = max(1, int(settings()["daily_store_wcoin_per_chip"]))
    chips = max(1, -(-int(wcoin) // rate))
    cut = 1.0 if original_prices_on() else float(data().get("chip_price_rate") or 1.0)   # (232) no cut there
    return max(1, int(chips * cut + 0.5))


def _roll_daily(st: dict, seed: str, keep=()) -> list:
    import random as _random
    rng = _random.Random(seed)
    have = owned_for_good(st)
    pool = [row for row in (data().get("daily_shop") or [])
            if int(row[1]) not in have and int(row[0]) not in keep and int(row[2]) > 0]
    out = []
    while pool and len(out) < DAILY_STORE_SIZE:
        row = rng.choices(pool, weights=[int(r[2]) for r in pool])[0]
        pool = [r for r in pool if r[0] != row[0] and r[1] != row[1]]
        out.append([int(row[0]), _daily_price(int(row[3]))])
    return out


def daily_store(st: dict, now: float | None = None) -> dict:
    """Today's Daily Store, made when the day is new: {"day", "items":
    [[goods, chips]], "rolls", "ends"}."""
    day = _today(now)
    ds = st.get("dstore")
    if not isinstance(ds, dict) or ds.get("day") != day or not ds.get("items"):
        ds = st["dstore"] = {"day": day, "rolls": 0,
                             "items": _roll_daily(st, f"{st.get('created', 0)}:{day}:0")}
    # a goods the player came to own since the roll (the login calendar's
    # day, a box, a pass step) gives way to another: the store showed it
    # ticked and it couldn't be bought (Nov 5: the calendar's Glitch
    # AUG A3 on day 3, then the same skin in their Daily Items)
    item_of = {int(r[0]): int(r[1]) for r in data().get("daily_shop") or []}
    have = owned_for_good(st)
    bought = {int(g) for g in ds.get("bought") or []}     # bought here today: stays, ticked
    stale = [g for g, _p in ds.get("items") or [] if item_of.get(int(g)) in have and int(g) not in bought]
    if stale:
        kept = [[g, p] for g, p in ds.get("items") or [] if int(g) not in {int(x) for x in stale}]
        fresh = _roll_daily(st, f"{st.get('created', 0)}:{day}:owned:{len(have)}",
                            [g for g, _p in ds.get("items") or []])
        ds["items"] = kept + fresh[:max(0, DAILY_STORE_SIZE - len(kept))]
        _log(st, f"Daily Store: {len(stale)} owned goods replaced")
    # today's pair at today's prices (a price change mid-day, Oct 26's cut,
    # applies at once, not at the next roll)
    wcoin = {int(r[0]): int(r[3]) for r in data().get("daily_shop") or []}
    ds["items"] = [[g, _daily_price(wcoin[int(g)]) if int(g) in wcoin else p] for g, p in ds.get("items") or []]
    return dict(ds, ends=next_daily_reset(now))


def refresh_daily_store(st: dict, now: float | None = None) -> tuple:
    """Refresh: a new pair for chips. (ok, why)."""
    if not settings()["daily_store"]:
        return False, "off"
    cost = int(settings()["daily_store_refresh_chips"])
    if int(st.get("chips", 0)) < cost:
        return False, "chips"
    ds = daily_store(st, now)
    st["chips"] = int(st.get("chips", 0)) - cost
    n = int(ds.get("rolls", 0)) + 1
    keep = [g for g, _p in ds.get("items") or []]
    st["dstore"] = {"day": ds["day"], "rolls": n,
                    "items": _roll_daily(st, f"{st.get('created', 0)}:{ds['day']}:{n}", keep) or ds.get("items")}
    _log(st, f"Daily Store refreshed for {cost} chips")
    return True, ""


def buy_daily(st: dict, goods: int, now: float | None = None) -> tuple:
    """One of today's Daily Store goods for its chips. (ok, why, new items)."""
    if not settings()["daily_store"]:
        return False, "off", []
    ds = daily_store(st, now)
    price = next((p for g, p in ds.get("items") or [] if int(g) == int(goods)), None)
    row = next((r for r in data().get("daily_shop") or [] if int(r[0]) == int(goods)), None)
    if price is None or row is None:
        return False, "not today", []
    item = int(row[1])
    if item in owned_for_good(st):
        return False, "owned", []
    if int(st.get("chips", 0)) < price:
        return False, "chips", []
    before = owned_items(st)
    st["chips"] = int(st.get("chips", 0)) - price
    st.setdefault("owned", []).append(item)
    st.setdefault("bought", []).append(item)
    if isinstance(st.get("dstore"), dict):
        st["dstore"].setdefault("bought", []).append(int(goods))
    _log(st, f"Daily Store: item {item} for {price} chips")
    return True, "", sorted(owned_items(st) - before)


# ---------------------------------------------------------------- battle pass
# The game's battle pass screen ("Operation", operation_info.xml and
# operation_step_reward_info.xml): passes 4-16, 100 steps each, 2,000 points
# a step. The server says which pass the player is on, its points and which
# steps have paid out (UserInfo 6c 68, login_flow.pass_msg). The game shows
# a pass only while its dates (in the game's own files, 2019-2024) are
# running: the launcher moves them (Prepare-IronsightGame.ps1).
#
# Oct 26, the owner: a pass for everyone that changes every pass_rotate_days, and
# /pass to pick another. Points go to the pass the player is on; every pass
# keeps its own points. A step reached pays its reward into Storage at once
# (the premium half too, with pass_premium): the game shows those steps as
# received.
PASS_EPOCH = 1792972800            # Mon 2026-10-26: the first pass's first day
PASS_SOURCE = SOURCE_CHALLENGE      # Storage source of a step reward


def pass_ids(all_passes: bool = False) -> list:
    """The passes in rotation order: 4-16 (the 2021 ones, pass 4 from Oct 26),
    then 1-3, remade (Oct 26), so adding them didn't move the rotation. The
    remade ones only once settings()["remade_passes"] is on (all_passes:
    them too, for an admin)."""
    ops = data().get("operations") or {}
    open_ = all_passes or bool(settings()["remade_passes"])
    game = settings().get("pass_order") == "game"
    return sorted((int(k) for k, o in ops.items() if open_ or not (o or {}).get("remade")),
                  key=lambda op: op if game else (op < 4, op))


def pass_epoch() -> int:
    """The first pass's first day (unix): settings "pass_start" (YYYY-MM-DD, UTC), else PASS_EPOCH."""
    day = str(settings().get("pass_start") or "").strip()
    if day:
        try:
            return int(_dt.datetime.strptime(day, "%Y-%m-%d").replace(tzinfo=_dt.timezone.utc).timestamp())
        except ValueError:
            pass
    return PASS_EPOCH


def rotation_pass(now: float | None = None) -> tuple:
    """(the pass everyone is on, when it changes: unix time)."""
    ids = pass_ids()
    if not ids:
        return None, None
    span = max(1, int(settings()["pass_rotate_days"])) * 86400
    t = int(now if now is not None else time.time())
    epoch = pass_epoch()
    n = max(0, (t - epoch) // span)
    return ids[n % len(ids)], epoch + (n + 1) * span


def current_pass(st: dict, now: float | None = None):
    bp = st.get("bp") or {}
    pick = bp.get("pick")
    if pick is not None and (settings().get("pass_pick", 1) or bp.get("remade_ok"))             and int(pick) in pass_ids(all_passes=bool(bp.get("remade_ok"))):
        return int(pick)
    return rotation_pass(now)[0]


def _pass_row(st: dict, op: int) -> dict:
    rows = st.setdefault("bp", {}).setdefault("ops", {})
    row = rows.get(str(int(op)))
    if not isinstance(row, dict):
        row = rows[str(int(op))] = {"points": 0, "got": []}
    return row


def _operation(op: int) -> dict:
    """A pass's data: passes 1-3 as the game had them once settings "original_passes" is on, else the remake."""
    if settings().get("original_passes"):
        o = (data().get("operations_original") or {}).get(str(int(op)))
        if o:
            return o
    return (data().get("operations") or {}).get(str(int(op))) or {}


def pass_name(op: int) -> str:
    """"Pass 4 Ultramarine" (the name the game gives the pass)."""
    name = (_operation(op).get("name") or "").strip()
    return f"Pass {int(op)} {name}" if name else f"Pass {int(op)}"


def pass_steps(op: int) -> list:
    return _operation(op).get("steps") or []


def pass_view(st: dict, now: float | None = None) -> dict:
    """What the battle pass screen shows: the pass, its points, the steps
    reached and the steps paid (bit n-1 for step n)."""
    op = current_pass(st, now)
    if op is None:
        return {"op": 0, "points": 0, "reached": 0, "got": 0, "premium": False}
    row = _pass_row(st, op)
    pts = int(row.get("points", 0))
    steps = pass_steps(op)
    reached = sum(1 for need, _g, _f in steps if pts >= need)
    got = 0
    for n in row.get("got") or []:
        if 1 <= int(n) <= 128:
            got |= 1 << (int(n) - 1)
    return {"op": op, "points": pts, "reached": reached, "got": got, "steps": len(steps),
            "premium": bool(settings()["pass_premium"]), "pick": (st.get("bp") or {}).get("pick"),
            "rotation": rotation_pass(now)}


def _pass_game_goods(op: int, step: int, goods: int) -> int:
    """With "pass_game_rewards": the game's own reward of a step the Revival swapped, when this server can give it
    (a boost; a rental with "timed_items"; a box it has a table for); else the step's goods."""
    if not settings().get("pass_game_rewards"):
        return goods
    d = data()
    table = "operations_original" if (settings().get("original_passes")
                                      and str(int(op)) in (d.get("operations_original") or {})) else "operations"
    g = (((d.get("pass_game_rewards") or {}).get(table) or {}).get(str(int(op))) or {}).get(str(int(step)))
    if not g:
        g = ((original_goods().get("pass_steps") or {}).get(str(int(op))) or {}).get(str(int(step)))
        if g and table == "operations" and outfit_package(g):
            return int(g)
        g = None
    if not g:
        return goods
    g = int(g)
    if g in (d.get("_boost_goods") or {}) or timed_goods(g) is not None or is_box(g):
        return g
    return goods


def _pass_reward(st: dict, goods: int) -> int:
    """The goods a step pays: its own, or GP when it can't be kept (or is
    an item the player has, with no_duplicates)."""
    s = settings()
    g = (data().get("goods") or {}).get(str(int(goods))) if goods else None
    if g is not None and g.get("kind") == "item" and s.get("no_duplicates") \
            and int(goods) not in (data().get("_boost_goods") or {}) \
            and int(g.get("item", 0)) in owned_for_good(st):
        g = None                           # (a boost is never a duplicate: it adds time)
    if g is not None:
        return int(goods)
    return int((data().get("gp_goods") or {}).get(str(int(s["pass_filler_gp"])), 0))


# The passes' boost steps paid 1,000 GP instead of their boost until Nov 10
# (tools/patch_pass_boosts.py; a player). Each account's
# steps reached before then get their boosts once, into Storage, the first
# time its pass rewards are paid after the fix (the GP stays theirs).
BOOST_BACKPAY_KEY = "boost_backpay"


def backpay_pass_boosts(st: dict, now: float | None = None) -> list:
    """File the boosts of the steps reached before the fix. Storage entries."""
    bp = st.setdefault("bp", {})
    owed = bp.get(BOOST_BACKPAY_KEY)
    if owed is None:
        boost = data().get("_boost_goods") or {}
        owed = []
        for op, row in sorted((bp.get("ops") or {}).items()):
            if not isinstance(row, dict):
                continue
            steps = pass_steps(int(op))
            for n in sorted(int(x) for x in row.get("got") or []):
                if 0 < n <= len(steps) and int(steps[n - 1][1] or 0) in boost:
                    owed.append(int(steps[n - 1][1]))
    out, left = [], []
    for g in owed:
        e = to_storage(st, g, PASS_SOURCE, now) if not left else None
        if e is None:
            left.append(g)                 # Storage full: later
        else:
            out.append(e)
    bp[BOOST_BACKPAY_KEY] = left
    if out:
        _log(st, f"battle pass boosts owed since Oct 27: {len(out)} filed")
    return out


# Dec 9 (a player; the owner): with
# "original_passes" on, the steps marked paid on passes 1-3 are the 100-step remake's, so an original step that the
# remake had paid by number (the Root Blaser R93 ...) showed done and was never given. Once per account and pass,
# every such step whose reward is an item the player doesn't have is marked unpaid again, so it pays like any step
# reached. Steps whose item they have, and GP / box / boost steps, stay done (they were paid once already).
ORIGINAL_UNCLAIM_KEY = "orig_checked"


def unclaim_original_steps(st: dict) -> int:
    """The steps above put back to unpaid. How many."""
    if not settings().get("original_passes"):
        return 0
    rows = (st.get("bp") or {}).get("ops") or {}
    goods_tbl = data().get("goods") or {}
    boost = {int(k) for k in (data().get("_boost_goods") or {})}
    owned = None
    back = 0
    for op in sorted((data().get("operations_original") or {}), key=lambda k: int(k)):
        row = rows.get(str(op))
        if not isinstance(row, dict) or row.get(ORIGINAL_UNCLAIM_KEY):
            continue
        steps = pass_steps(int(op))
        got = set(int(n) for n in row.get("got") or [])
        if owned is None:
            owned = owned_items(st)
        drop = set()
        for n in got:
            if not 0 < n <= len(steps):
                continue
            gid = int(steps[n - 1][1] or 0)
            g = goods_tbl.get(str(gid)) or {}
            name = str(g.get("name") or "").lower()
            if g.get("kind") != "item" or gid in boost or int(g.get("item", 0)) < 1000 \
                    or "box" in name or "ticket" in name:
                continue                   # GP, chips, boxes, boosts, tickets: used up, not owned
            if int(g["item"]) not in owned:
                drop.add(n)
        row["got"] = sorted(got - drop)
        row[ORIGINAL_UNCLAIM_KEY] = 1
        back += len(drop)
    if back:
        _log(st, f"battle passes 1-3 (original): {back} steps the remake had marked paid, to pay again")
    return back


# Dec 9 (a player): with "original_passes" on,
# step 1 of passes 1-3 (the pass's emblem + title package) and step 34 of passes 1-2 (the Blue Primary Weapon Select
# Box) went into Storage as 5,000 GP: progression_data had neither (tools/original_passes.py now adds them:
# "pass_packages", "boxes"). Once per account, each such step already paid gets its real reward into Storage too
# (the GP stays theirs); a package only while something in it is missing.
ORIGINAL_CONTENTS_KEY = "contents_backpay"


def backpay_original_contents(st: dict, now: float | None = None) -> list:
    """The packages / boxes owed for the steps above. Storage entries."""
    if not settings().get("original_passes"):
        return []
    bp = st.get("bp") or {}
    if bp.get(ORIGINAL_CONTENTS_KEY):
        return []
    d = data()
    packages = d.get("pass_packages") or {}
    boxes = d.get("boxes") or {}
    goods_tbl = d.get("goods") or {}
    rows = bp.get("ops") or {}
    owned = owned_items(st)
    out = []
    for op in sorted((d.get("operations_original") or {}), key=lambda k: int(k)):
        row = rows.get(str(op))
        if not isinstance(row, dict):
            continue
        steps = pass_steps(int(op))
        for n in sorted(int(x) for x in row.get("got") or []):
            if not 0 < n <= len(steps):
                continue
            g = int(steps[n - 1][1] or 0)
            if str(g) in packages:
                inside = [int((goods_tbl.get(str(i)) or {}).get("item") or 0) for i in packages[str(g)]]
                if all(it in owned for it in inside if it):
                    continue
            elif str(g) not in boxes or (goods_tbl.get(str(g)) or {}).get("kind") == "box":
                continue                    # (kind "box" ones always went in as boxes)
            e = to_storage(st, g, PASS_SOURCE, now)
            if e is None:
                return out                  # Storage full: the rest next time (key not set)
            out.append(e)
    st.setdefault("bp", {})[ORIGINAL_CONTENTS_KEY] = 1
    if out:
        _log(st, f"battle passes 1-3 (original): {len(out)} step packages / boxes that had paid GP")
    return out


def pay_pass_steps(st: dict, op: int | None = None, now: float | None = None) -> list:
    """File the reward of every step reached and not yet paid. Returns the
    Storage entries."""
    try:
        unclaim_original_steps(st)
    except Exception:
        pass
    back = []
    try:
        back += backpay_original_contents(st, now)
    except Exception:
        pass
    if settings().get("pass_boost_backpay", True):
        try:
            back += backpay_pass_boosts(st, now)
        except Exception:
            pass
    op = current_pass(st, now) if op is None else int(op)
    if op is None:
        return back
    out, full = _pay_pass(st, op, now)
    # Nov 29 (a player, the Centaurus AR-57): a pass's
    # steps went unpaid for good when Storage was full as they were reached (passes 2, 3 and 12-16 at 200,000
    # points, nothing paid), since only the pass the player is on was ever paid again. Every other pass with
    # steps reached and not paid is paid too, while Storage has room.
    if settings().get("pass_pay_all", 1):
        for other in sorted(int(k) for k in ((st.get("bp") or {}).get("ops") or {}) if str(k).isdigit()):
            if full or other == op or not pass_steps(other):
                continue
            more, full = _pay_pass(st, other, now)
            out += more
    return back + out


def _pay_pass(st: dict, op: int, now: float | None = None) -> tuple:
    """File the reward of every step of pass op reached and not yet paid. (Storage entries, Storage full)."""
    row = _pass_row(st, op)
    got = set(int(n) for n in row.get("got") or [])
    pts = int(row.get("points", 0))
    premium = bool(settings()["pass_premium"])
    out, full = [], False
    for n, (need, goods, free) in enumerate(pass_steps(op), 1):
        if pts < need or n in got or not (free or premium):
            continue
        game = _pass_game_goods(op, n, goods)
        g = game if game != goods else _pass_reward(st, goods)     # the game's own: given as it is (boost, rental, box)
        e = to_storage(st, g, PASS_SOURCE, now) if g else None
        if g and e is None:
            full = True
            break                          # Storage full: the rest pay later
        got.add(n)
        if e is not None:
            out.append(e)
    row["got"] = sorted(got)
    # Dec 18: passes 5-16 have a completion reward in operation_info.xml
    # (complete_reward: the "Dawn of the Desert Completed" ... emblems), which nothing paid. It goes into Storage
    # once the last step is reached, once per account and pass (row "done"); an account that finished a pass
    # before gets it at its next pass payout.
    comp = int(_operation(op).get("complete") or 0)
    if comp and not full and not row.get("done") and settings().get("pass_complete_reward", 1) \
            and pass_finished(st, op):
        e = to_storage(st, comp, PASS_SOURCE, now)
        if e is None:
            full = True
        else:
            row["done"] = 1
            out.append(e)
    cos = {int(k) for k in ((data().get("pass_cosmetics") or {}).get(str(op)) or {})}
    if cos & got:
        row["cos"] = sorted(set(int(n) for n in row.get("cos") or []) | (cos & got))
    if out:
        _log(st, f"battle pass {op}: {len(out)} step rewards")
    return out, full


def pass_cosmetics_due(st: dict, now: float | None = None) -> list:
    """Battle passes 1-3 got their own emblem (step 34) and title (step 80)
    on Oct 27, as passes 4-16 have theirs (the owner; the
    game has no dog tag for them). A player who had reached those steps
    before, when they paid GP or chips, gets them once, into Storage."""
    out = []
    if settings().get("original_passes"):
        return out      # the original passes give their own emblem + title at step 1; 34 / 80 are other steps
    rows = (st.get("bp") or {}).get("ops") or {}
    for op, steps in (data().get("pass_cosmetics") or {}).items():
        row = rows.get(str(op))
        if not isinstance(row, dict):
            continue
        got = set(int(n) for n in row.get("got") or [])
        done = set(int(n) for n in row.get("cos") or [])
        for step, goods in sorted(steps.items(), key=lambda kv: int(kv[0])):
            step = int(step)
            if step not in got or step in done:
                continue
            e = to_storage(st, int(goods), PASS_SOURCE, now)
            if e is None:
                break                      # Storage full: next time
            done.add(step)
            out.append(e)
        if done:
            row["cos"] = sorted(done)
    if out:
        _log(st, f"battle pass 1-3 emblems / titles: {len(out)} into Storage")
    return out


def add_pass_points(st: dict, points: int, now: float | None = None) -> dict:
    """A match's points on the pass the player is on, and the steps they
    reach paid. {"op", "points", "gain", "reached_before", "reached", "storage"}."""
    op = current_pass(st, now)
    if op is None or not settings()["battle_pass"]:
        return {"op": op, "gain": 0, "storage": []}
    row = _pass_row(st, op)
    before = pass_view(st, now)["reached"]
    top = (pass_steps(op) or [[0]])[-1][0]
    gain = max(0, int(points))
    row["points"] = min(int(row.get("points", 0)) + gain, max(top, 0))
    stored = pay_pass_steps(st, op, now)
    reached = pass_view(st, now)["reached"]
    out = {"op": op, "points": row["points"], "gain": gain, "reached_before": before,
           "reached": reached, "storage": stored}
    nxt = next_unfinished_pass(st, op) if reached >= len(pass_steps(op)) and before < reached else None
    if nxt is not None and settings()["pass_auto_next"]:
        st.setdefault("bp", {})["pick"] = int(nxt)
        out["next_pass"] = int(nxt)
        _log(st, f"battle pass {op} finished: on to {pass_name(nxt)}")
    return out


def pass_finished(st: dict, op: int) -> bool:
    steps = pass_steps(op)
    return bool(steps) and int(_pass_row(st, op).get("points", 0)) >= int(steps[-1][0])


def next_unfinished_pass(st: dict, op: int):
    """The first pass after op, in rotation order (around), with steps
    still to reach; None when every one is finished."""
    ids = pass_ids(all_passes=bool((st.get("bp") or {}).get("remade_ok")))
    if not ids:
        return None
    i = ids.index(int(op)) if int(op) in ids else -1
    for k in range(1, len(ids) + 1):
        cand = ids[(i + k) % len(ids)]
        if cand != int(op) and not pass_finished(st, cand):
            return cand
    return None


def buy_pass_steps(st: dict, op: int, count: int, now: float | None = None) -> tuple:
    """The pass screen's promote: count steps of the pass the player is on
    for chips (operation_info.xml step_pass_cost a step, 15; the game checks
    the same price against the chips it was told). (ok, why, Storage entries)."""
    if not settings()["battle_pass"] or int(op) != current_pass(st, now):
        return False, "not your pass", []
    o = _operation(op)
    steps = o.get("steps") or []
    count = int(count)
    reached = pass_view(st, now)["reached"]
    if count <= 0 or reached + count > len(steps):
        return False, "steps", []
    price = int(o.get("step_cost", 0)) * count
    if price <= 0 or int(st.get("chips", 0)) < price:
        return False, "chips", []
    st["chips"] = int(st.get("chips", 0)) - price
    row = _pass_row(st, op)
    row["points"] = max(int(row.get("points", 0)), int(steps[reached + count - 1][0]))
    _log(st, f"battle pass {op}: {count} steps for {price} chips")
    paid = pay_pass_steps(st, op, now)
    nxt = next_unfinished_pass(st, op) if pass_finished(st, op) else None
    if nxt is not None and settings()["pass_auto_next"]:
        st.setdefault("bp", {})["pick"] = int(nxt)          # (as add_pass_points)
        _log(st, f"battle pass {op} finished: on to {pass_name(nxt)}")
    return True, "ok", paid


def pick_pass(st: dict, op, admin: bool = False) -> tuple:
    """/pass <n>: (ok, why). None (or "auto") goes back to the rotation. An
    admin may pick a remade pass before they are open to everyone."""
    bp = st.setdefault("bp", {})
    if op is None:
        bp.pop("pick", None)
        return True, "rotation"
    if not settings().get("pass_pick", 1) and not admin:
        return False, "the pass changes for everyone at once here (no picks)"
    if int(op) not in pass_ids(all_passes=admin):
        return False, "no such pass"
    bp["pick"] = int(op)
    if admin and int(op) not in pass_ids():
        bp["remade_ok"] = True
    return True, "picked"


# ---------------------------------------------------------------- missions
# Match events: ("kill", {"gun", "headshot", "kind", "melee"}), ("assist", {}),
# ("match", {"mode", "map", "won"}), ("drone_use", {"drone", "attack"}),
# ("destroy_drone", {"gun", "drone"}) (the drone ones since Oct 26: no
# drone challenge had ever moved).
DRONE_TACTICAL, DRONE_OFFENSIVE = 3110, 3111      # a challenge's weapon_category for drone kinds
# game mode -> the mode word of the challenge actions (tdm_mode_win_count...),
# by gamemode_info.xml base_game_mode: the Team Deathmatch variants count as
# tdm, Sniper Match Solo as ffa, the Search and Destroy ones as snd, Secure
# Point as dom
MODE_KEYS = {1: "tdm", 57: "tdm", 61: "tdm", 62: "tdm", 65: "tdm", 67: "tdm", 70: "tdm",
             2: "ffa", 71: "ffa", 5: "snd", 59: "snd", 60: "snd", 14: "dom", 58: "dom",
             53: "ctf", 68: "ctf", 56: "gdm", 23: "take",
             # Nov 4, the Achievements screen's Mode tab: GunGame (its wins
             # are "gdm"), Team Battle Royal, Battle Royal, Duel, Cyborg, Front Line
             55: "gdm", 49: "tbr", 45: "br", 50: "duel", 54: "cyb", 3: "fline",
             # Dec 17: the two single-player Missions, "EMP
             # Re-operation" and "Destroy mission" (one challenge each)
             29: "epr", 32: "des",
             # Dec 17 (fix-reuse audit): Pistol Match, a Secure Point game (gamemode_info base_game_mode scp, as 14)
             64: "dom"}
# (Dec 18; Menus flagged Pistol Match wins counting for the Secure Point achievements) the official server
# counted a special mode under its own word, not its base mode's: the three official Shotgun Match TDM (70)
# recordings carry ChangeChallenge cc for shotgun_mode_join_count (3) and shotgun_mode_win_count (1) and none for a
# tdm one, while 6 of 57 Team Deathmatch recordings count tdm_mode_join_count and 34 tdm_mode_win_count. The game's
# challenge_info.xml has these words: pistol_battle (9041/9042 "pistol capture mode": Pistol Match 64; 9043 its kills
# with condition_mode 64), rocket_battle (Rocketman 62), crossbow_battle (Crossbow Battle 65), sniper_team (Team
# Sniper Match 61), sniper_solo (Sniper Match Solo 71; 229 with condition_mode 71), shotgun (70). Progression setting
# "own_mode_words" (0 = MODE_KEYS as before; 1 in the original copy): these modes count under their own word only.
# Pistol Match TDM (67) and CTF (68) have no word of their own: they stay as MODE_KEYS has them.
OWN_MODE_KEYS = {61: "sniper_team", 62: "rocket_battle", 64: "pistol_battle", 65: "crossbow_battle",
                 70: "shotgun", 71: "sniper_solo"}


# A Ranked Match (48) is played on Search and Destroy Classic's rules, but the game's files give it no XP, no GP and no
# word: a won one paid nothing, added nothing to the battle pass and didn't count as a Search and Destroy win (Dec 24).
# With progression setting "ranked_as_snd" (default 0: as before) it pays and counts as Search and Destroy Classic (59);
# so does a queued Clan Match (35), played on the same rules.
RANKED_AS_SND = {48: 59, 35: 59}


def _paid_as(mode):
    try:
        return RANKED_AS_SND.get(mode, mode) if settings().get("ranked_as_snd") else mode
    except Exception:
        return mode


def mode_key(mode):
    """The mode word a match counts under (MODE_KEYS, or the mode's own with "own_mode_words")."""
    mode = _paid_as(mode)
    try:
        if settings().get("own_mode_words") and mode in OWN_MODE_KEYS:
            return OWN_MODE_KEYS[mode]
    except Exception:
        pass
    return MODE_KEYS.get(mode)


RANK_MODES = (48, 57, 58)          # Ranked Match, TDM Rank, Secure Point Rank
CLAN_MODES = (35,)
MAP_KEYS = {1001: "titan", 1004: "observertory", 1005: "cloud9", 1006: "mart", 1007: "oceanfront",
            1008: "ironwork", 1009: "dam", 1011: "outpost", 1013: "broadcast", 1014: "island",
            1015: "harvest", 1016: "discovery", 1017: "airport", 1019: "tower", 1020: "cruise",
            1022: "rust", 1024: "station", 1025: "haruyama", 1027: "paloo", 1028: "gasstation", 1021: "downtown"}
MELEE_CATEGORY = 14


def _gun_category(gun) -> int | None:
    w = data().get("weapons", {}).get(str(gun))
    return w.get("category") if w else None


def _mode_ok(m: dict, mode) -> bool:
    """A mission's "mode": a game mode number (5) or a mode word ("snd" =
    every Search and Destroy mode)."""
    want = m.get("mode")
    if want in (None, "", -1, 0):
        return True
    return str(want) in (str(mode), mode_key(mode))


def _matches(m: dict, event: str, info: dict) -> int:
    """How much this event counts toward mission/challenge m (0 = not at all)."""
    action = m.get("action", "")
    gun = info.get("gun")
    if event == "kill" and action == "attach_kill":
        # attachment mastery ("Kill 50 enemies with the Viper Scope
        # equipped"): "guns" holds the attachment's family (attach_info
        # index, 19 the Viper; a skin like Gold Viper counts as its family),
        # info["attach"] the families on the gun that made the kill. Never
        # counted before (Oct 31)
        want = {int(g) for g in m.get("guns") or []}
        if not want or not want & {int(a) for a in info.get("attach") or []}:
            return 0
        if m.get("map") and int(m["map"]) != info.get("map"):
            return 0
        return 1 if _mode_ok(m, info.get("mode")) else 0
    if event == "kill":
        guns = m.get("guns") or ([int(m["gun"])] if m.get("gun", -1) not in (-1, None) else [])
        if guns and gun not in {int(g) for g in guns}:
            return 0
        wc = m.get("weapon_category", -1)
        cats = ({int(x) for x in wc} if isinstance(wc, list)
                else set() if wc in (-1, None) else {int(wc)})
        if cats and _gun_category(gun) not in cats:
            return 0                       # e.g. 1100-1104: every secondary weapon
        if m.get("map") and int(m["map"]) != info.get("map"):
            return 0
        if not _mode_ok(m, info.get("mode")):
            return 0
        if action == "kill":
            return 1
        if action == "headshot":
            return 1 if info.get("headshot") else 0
        if action == "melee_count":
            return 1 if _gun_category(gun) == MELEE_CATEGORY else 0
        if action == "revenge":
            return 1 if info.get("kind") == 0x0A or info.get("revenge") else 0
        if action == "shutdown":
            return 1 if info.get("kind") in (0x0E, 0x0F, 0x10) or info.get("shutdown") else 0
        # Nov 4 (a player, the Action tab): Please Calm Down ("Kill the top
        # ranked enemy"), Robot Destruction ("Destroy Robot Players"),
        # Eliminate Players as a Robot
        if action == "kingslayer":
            return 1 if info.get("king") else 0
        if action == "kill_robot":
            return 1 if info.get("victim_robot") else 0
        if action == "kill_with_robot":
            return 1 if info.get("robot") else 0
        if action == "kill_gm_support_robot":
            return 1 if info.get("victim_gm_robot") else 0
        if action == "kill_gm_robot":
            return 1 if info.get("victim_gm") else 0
        # Exposed I-V ("Kill N enemies marked by yourself"): the victim was
        # on the map from one of the killer's own drones' sightings
        if action == "detect_kill":
            return 1 if info.get("marked") else 0
        return 0
    if event == "match":
        mode, mp, won = info.get("mode"), info.get("map"), info.get("won")
        if m.get("map") and int(m["map"]) != mp:
            return 0
        if not _mode_ok(m, mode):
            return 0
        key = mode_key(mode) or ""
        if action == "match_count":
            return 1
        # Nov 4: Team MVP / Star (the most score in your team), Cupid's
        # Challenge (a match with someone from your party), ranked and clan
        # matches, Duel King
        if action == "mvp_team":
            return 1 if info.get("mvp_team") else 0
        if action == "party_play":
            return 1 if info.get("party") else 0
        if action == "rank_match_join":
            return 1 if mode in RANK_MODES else 0
        if action == "rank_match_win":
            return 1 if won and mode in RANK_MODES else 0
        if action == "clan_match_join":
            return 1 if mode in CLAN_MODES else 0
        if action == "special_duel_mode_win_count":
            return 1 if won and key == "duel" else 0
        if action == "win_count":
            return 1 if won else 0
        # (Dec 18) an event row (Crossbow Match 9050-9051: crossbow_battle_*) counts under the
        # mode's own word too, with own_mode_words off (main): the other challenges keep MODE_KEYS there
        keys = {key, OWN_MODE_KEYS.get(mode, key)} if m.get("category") == EVENT_CATEGORY else {key}
        if action.endswith("_mode_win_count"):
            return 1 if won and action in {f"{k}_mode_win_count" for k in keys} else 0
        if action.endswith("_mode_join_count"):
            return 1 if action in {f"{k}_mode_join_count" for k in keys} else 0
        if action.endswith("_win") and action[:-4] == MAP_KEYS.get(mp):
            return 1 if won else 0
        return 0
    if event in ("drone_use", "destroy_drone"):
        if action != event:
            return 0
        # drone_use: "guns" are drone_info indexes ("Use a Spy Drone": 1, 2),
        # weapon_category 3110 / 3111 = any tactical / offensive drone;
        # destroy_drone: "guns" are the gun it was shot down with (EMP
        # Launcher 198, MSGL 205)
        key = info.get("drone") if event == "drone_use" else info.get("gun")
        guns = {int(g) for g in m.get("guns") or []}
        if guns and key not in guns:
            return 0
        wc = m.get("weapon_category", -1)
        if event == "drone_use" and wc in (DRONE_TACTICAL, DRONE_OFFENSIVE):
            if int(bool(info.get("attack"))) != (1 if wc == DRONE_OFFENSIVE else 0):
                return 0
        if m.get("map") and int(m["map"]) != info.get("map"):
            return 0
        if not _mode_ok(m, info.get("mode")):
            return 0
        return 1
    if event == CHALLENGE_DONE:
        return int(info.get("n", 0)) if action == "challenge_count" else 0
    return 1 if action == event else 0


# what the server can count (the daily missions about other modes and rank
# matches are left out of the draw; drone use and drone kills since Oct 26)
DAILY_ACTIONS = {"kill", "headshot", "win_count", "match_count", "drone_use", "destroy_drone", "tdm_mode_win_count",
                 "snd_mode_win_count", "ffa_mode_win_count", "ctf_mode_win_count", "dom_mode_win_count",
                 "tdm_mode_join_count", "snd_mode_join_count", "ffa_mode_join_count",
                 "ctf_mode_join_count", "dom_mode_join_count",
                 # Dec 17: the Ranked Match contracts (daily_d-f: win 3 / 5, play 5 / 6; "play 6" gave the Ranked
                 # Match Supply Box 96243001), drawn when match_settings progression "daily" lists them
                 "rank_match_join", "rank_match_win"}
# the modes left out of the draw until both ran with their own rules (settings "daily_all_modes")
DAILY_MODE_ACTIONS = {"take_mode_win_count", "take_mode_join_count", "gdm_mode_win_count", "gdm_mode_join_count"}


def daily_ids(day: str) -> list:
    """The game's daily missions for a day, the same for everyone: per
    group (daily_a/b/c) the configured number, picked by the date."""
    import hashlib
    chal = data().get("challenges", [])
    out = []
    acts = DAILY_ACTIONS | DAILY_MODE_ACTIONS if settings().get("daily_all_modes") else DAILY_ACTIONS
    for group, n in sorted(settings()["daily"].items()):
        pool = sorted(c["index"] for c in chal if c["category"] == group and c["action"] in acts)
        if not pool:
            continue
        h = int(hashlib.sha256(f"{day}/{group}".encode()).hexdigest(), 16)
        for k in range(min(int(n), len(pool))):
            out.append(pool[(h + k * 7919) % len(pool)])
    return out


def _refresh_daily(st: dict, now: float | None = None) -> dict:
    day = _today(now)
    dl = st.setdefault("daily", {})
    if dl.get("day") != day:
        dl.update(day=day, ids=daily_ids(day), count={}, done=[], done_at={})
    else:
        # more a day than when today's were drawn (three became six on Nov 10):
        # the same first ones, counts kept, the rest added
        ids = daily_ids(day)
        have = list(dl.get("ids") or [])
        if len(have) < len(ids) and set(have) <= set(ids):
            dl["ids"] = have + [i for i in ids if i not in have]
    return dl


def next_daily_reset(now: float | None = None) -> int:
    """Unix time of the next UTC midnight, when the daily missions change."""
    t = now if now is not None else time.time()
    return int(t // 86400 + 1) * 86400


def challenge_records(st: dict, now: float | None = None) -> list:
    """(index, count, done time, claim time) for LoadingChallenge: today's
    daily missions, the challenges being worked on and the finished ones."""
    chal = data().get("_challenges", {})
    out = []
    dl = _refresh_daily(st, now)
    for cid in dl["ids"]:
        if cid in chal:
            done_at = int(dl.get("done_at", {}).get(str(cid), 0)) if cid in dl["done"] else 0
            out.append((cid, min(dl["count"].get(str(cid), 0), chal[cid]["count"]), done_at, 0))
    ch = st.get("challenges", {})
    for cid in active_challenges(st, now):
        out.append((cid, min(ch.get("count", {}).get(str(cid), 0), chal[cid]["count"]), 0, 0))
    for cid in ch.get("done", []):
        if cid in chal:
            t = int(ch.get("done_at", {}).get(str(cid), 0)) or int(st.get("created", 0)) or 1
            out.append((cid, chal[cid]["count"], t, t if paid_at_once(cid) else 0))
    return out


def paid_at_once(cid) -> bool:
    """A Battle Pass challenge: its reward goes to Storage when it is done. The pass screen draws a done one without a
    claim time as "Get Reward" (reward_state 3, 0x1401d5920) for good; with one it says it is received (Dec 23)."""
    return (data().get("_challenges", {}).get(int(cid)) or {}).get("category") == "operation_pass"


# Challenges kept off the list (the game shows only the ones the server
# lists): Supporters & GM Robot Destruction I-V needs kills of players
# wearing the GM or Supporters robot, which nobody can wear on our servers
# (a player, Nov 3; the owner's pick Nov 6: hide it).
HIDDEN_CHALLENGE_ACTIONS = frozenset({"kill_gm_support_robot"})


# (Dec 18) the game's own event challenges in a Revival event. Match setting
# "event_calendar" (top level of match_settings.json, beside "progression"): a list of windows
#   {"id": "winter-2026", "title": "Holy Ironsight Day", "start": "2026-12-21", "end": "2027-01-18",
#    "rows": [8595, 8596, 8597, 8598, 8599], "reward_swap": {"8604": [95333001, 95333001, 95333001]}}
# start / end are UTC days, both counted. A listed row (challenge_info.xml category "event", put in progression_data
# by tools/patch_event_challenges.py) is served while its window runs: a chain from its first listed step, each next
# step once the one before it is done (from 0, as the other chains). It counts and pays as any challenge, with the
# window's reward_swap goods in place of the game's (for goods not in our tables), and no chips (the game's event rows
# paid their goods alone). Rows outside every running window are not listed, so they don't count. Finished ones stay
# finished (a row is done once per account, as every challenge). Unset or [] = no event rows, as before.
EVENT_CATEGORY = "event"
_EVENT_KEPT: list = [None, []]           # the settings document, its checked windows


def _event_day(text):
    try:
        return _dt.date.fromisoformat(str(text)[:10])
    except (TypeError, ValueError):
        return None


def event_calendar() -> list:
    """event_calendar's windows, checked: [{"id", "start", "end" (dates), "rows" [int], "swap" {int: [int]}}]. A
    window with a bad date or no rows is left out; a bad row or goods is left out of its window."""
    doc = _match_settings()
    if _EVENT_KEPT[0] is doc and doc is not None:
        return _EVENT_KEPT[1]
    raw = doc.get("event_calendar") if isinstance(doc, dict) else None
    out = []
    for w in raw if isinstance(raw, list) else []:
        if not isinstance(w, dict):
            continue
        start, end = _event_day(w.get("start")), _event_day(w.get("end"))
        rows = []
        for r in w.get("rows") if isinstance(w.get("rows"), list) else []:
            try:
                rows.append(int(r))
            except (TypeError, ValueError):
                continue
        swap = {}
        sw = w.get("reward_swap")
        for k, goods in (sw.items() if isinstance(sw, dict) else []):
            try:
                swap[int(k)] = [int(g) for g in goods]
            except (TypeError, ValueError):
                continue
        if start is None or end is None or end < start or not rows:
            continue
        out.append({"id": str(w.get("id") or ""), "start": start, "end": end, "rows": rows, "swap": swap})
    _EVENT_KEPT[:] = [doc, out]
    return out


def event_rows(now: float | None = None) -> dict:
    """{row: its window} for the event rows whose window runs now (UTC day)."""
    day = _dt.datetime.fromtimestamp(now if now is not None else time.time(), _dt.timezone.utc).date()
    out = {}
    for w in event_calendar():
        if w["start"] <= day <= w["end"]:
            for r in w["rows"]:
                out.setdefault(r, w)
    return out


def event_reward_swap(index: int):
    """The goods an event row pays instead of the game's (the first window listing a swap for it), or None."""
    for w in event_calendar():
        if int(index) in w["swap"]:
            return list(w["swap"][int(index)])
    return None


# A report (complete the second Mission): the game's file neither starts it by itself (basic_state false)
# nor has another achievement lead to it, the only one of its kind, so it could never be earned. Progression setting
# "second_mission_challenge" (default 0: as the original): 1 = it counts from the start, as the first Mission's does.
SECOND_MISSION = 20008


def active_challenges(st: dict, now: float | None = None) -> list:
    """The weapon / weapon-type / drone challenges a player is on: the first
    of each chain, then the next once one is done; and the event rows of a
    running event_calendar window."""
    chal = data().get("_challenges", {})
    done = set(st.get("challenges", {}).get("done", []))
    out = []
    second_mission = bool(settings().get("second_mission_challenge"))
    season = None
    if settings().get("pass_challenges"):
        try:
            season = current_pass(st)
        except Exception:
            season = None
    for c in chal.values():
        if c.get("action") in HIDDEN_CHALLENGE_ACTIONS:
            continue
        if c["category"] == "operation_pass":
            # (q1218e) a pass season's own challenges, while that pass is the player's pass
            if season is not None and int(c.get("season") or 0) == int(season) and c["index"] not in done:
                out.append(c["index"])
            continue
        # "tactical": the drone challenges ("Tactical Drone Trial", "Spy
        # Game"), counted since Oct 26
        # "attachments": the scope / attachment mastery chains (attach_kill),
        # counted since Oct 31 (a player)
        # "operation": the Mode tab (mode wins, Team MVP, bombs), since Nov 4
        if c["category"] not in ("weapons", "weapon_type", "etc", "map", "tactical", "attachments", "operation"):
            continue
        if c["index"] in done:
            continue
        if c["basic"] or (second_mission and c["index"] == SECOND_MISSION):
            out.append(c["index"])
    # follow chains past the finished ones
    for idx in list(done):
        nxt = chal.get(idx, {}).get("next", 0)
        while nxt and nxt in done:
            nxt = chal.get(nxt, {}).get("next", 0)
        if (nxt and nxt > 0 and nxt in chal and nxt not in out
                and chal[nxt].get("action") not in HIDDEN_CHALLENGE_ACTIONS
                and chal[nxt].get("category") != EVENT_CATEGORY):        # (xmas_event) only inside a window
            out.append(nxt)
    ev = event_rows(now)
    if ev:
        prev = {int(c["next"]): c["index"] for c in chal.values()
                if c.get("category") == EVENT_CATEGORY and int(c.get("next") or 0) > 0}
        for idx in sorted(ev):
            c = chal.get(idx)
            if c is None or c.get("category") != EVENT_CATEGORY or idx in done or idx in out:
                continue
            before = prev.get(idx)
            if before is None or before not in ev or before in done:
                out.append(idx)
    return sorted(out)


_MISSIONS = None                   # (file key, the checked missions)
REPEATS = ("daily", "weekly", "once")


def _clean_mission(m) -> dict | None:
    """One hand-written mission, checked and in fixed types (id a string,
    count and rewards numbers), or None to skip it: a mistake in
    missions.json must not stop the others or a match's award."""
    if not isinstance(m, dict):
        return None
    mid = str(m.get("id") or "").strip()
    action = m.get("action")
    if not mid or not isinstance(action, str) or not action:
        return None
    repeat = m.get("repeat") or "once"
    if repeat not in REPEATS:
        return None
    try:
        r = m.get("reward") or {}
        if not isinstance(r, dict):
            return None
        reward = {"gp": max(0, int(r.get("gp") or 0)), "xp": max(0, int(r.get("xp") or 0)),
                  "goods": [int(g) for g in (r.get("goods") or [])],
                  "items": [int(i) for i in (r.get("items") or [])]}
        out = dict(m)
        out.update(id=mid, action=action, repeat=repeat, count=max(1, int(m.get("count", 1))),
                   reward={k: v for k, v in reward.items() if v},
                   guns=[int(g) for g in (m.get("guns") or [])])
        for key in ("gun", "weapon_category", "map"):
            if out.get(key) is not None:
                out[key] = int(out[key])
        if out.get("mode") is not None and not isinstance(out["mode"], (int, str)):
            return None
        for key in ("start", "end"):
            if out.get(key) and not _iso(out[key]):
                return None
    except (TypeError, ValueError):
        return None
    return out


def custom_missions(now: float | None = None) -> list:
    """data/missions.json (checked once per change of the file), the ones
    running now."""
    global _MISSIONS
    try:
        st = os.stat(MISSIONS_PATH)
    except OSError:
        return []
    key = (st.st_mtime_ns, st.st_size)
    cur = _MISSIONS
    if cur is None or cur[0] != key:
        try:
            with open(MISSIONS_PATH, encoding="utf-8") as fh:
                doc = json.load(fh)
        except (OSError, ValueError):
            doc = {}
        raw = doc.get("missions") if isinstance(doc, dict) else None
        seen, missions = set(), []
        for m in raw if isinstance(raw, list) else []:
            c = _clean_mission(m)
            if c is not None and c["id"] not in seen:
                seen.add(c["id"])
                missions.append(c)
        cur = _MISSIONS = (key, missions)
    t = now if now is not None else time.time()
    return [m for m in cur[1]
            if not (m.get("start") and _iso(m["start"]) > t) and not (m.get("end") and _iso(m["end"]) < t)]


def _iso(text: str) -> float:
    try:
        return _dt.datetime.fromisoformat(str(text).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return 0.0


def _period(repeat: str, now: float | None = None) -> str:
    return {"daily": _today(now), "weekly": _week(now)}.get(repeat or "once", "once")


def _custom_reward(st: dict, m: dict) -> dict:
    r = m.get("reward") or {}
    got = {}
    if r.get("gp"):
        st["gp"] = int(st.get("gp", 0)) + int(r["gp"])
        got["gp"] = int(r["gp"])
    if r.get("xp"):
        got["levels"] = add_xp(st, int(r["xp"]))
        got["xp"] = int(r["xp"])
    for goods in r.get("goods", []) or []:
        got.setdefault("items", []).append(grant_goods(st, int(goods)))
    for item in r.get("items", []) or []:
        if int(item) not in st.setdefault("owned", []):
            st["owned"].append(int(item))
            got.setdefault("items", []).append({"item": int(item)})
    return got


def record(st: dict, event: str, info: dict, now: float | None = None) -> list:
    """Count one match event toward the player's missions; pay out the ones
    finished. Returns [(kind, id, count, target, done, reward)] for every
    mission it moved (kind: daily / challenge / custom)."""
    moved = []
    chal = data().get("_challenges", {})
    # daily
    dl = _refresh_daily(st, now)
    for cid in dl["ids"]:
        c = chal.get(cid)
        if c is None or cid in dl["done"]:
            continue
        n = _matches(c, event, info)
        if not n:
            continue
        cnt = dl["count"][str(cid)] = dl["count"].get(str(cid), 0) + n
        reward = {}
        if cnt >= c["count"]:
            dl["done"].append(cid)
            dl.setdefault("done_at", {})[str(cid)] = int(now or time.time())
            reward = _pay_challenge(st, c, SOURCE_DAILY, now)
            _log(st, f"daily mission {c['name']} done")
        moved.append(("daily", cid, min(cnt, c["count"]), c["count"], cnt >= c["count"], reward))
    # challenges
    ch = st.setdefault("challenges", {"count": {}, "done": []})
    for cid in active_challenges(st, now):
        c = chal[cid]
        n = _matches(c, event, info)
        if not n:
            continue
        cnt = ch["count"][str(cid)] = ch["count"].get(str(cid), 0) + n
        reward = {}
        if cnt >= c["count"]:
            ch["done"].append(cid)
            ch.setdefault("done_at", {})[str(cid)] = int(now or time.time())
            reward = _pay_challenge(st, c, SOURCE_CHALLENGE, now)
            _log(st, f"challenge {c['name']} done")
            # the next one in the chain starts from 0 (official 22.rep: 9108
            # done at 250/250, then 9109 at 0 of 550)
        moved.append(("challenge", cid, min(cnt, c["count"]), c["count"], cnt >= c["count"], reward))
    # drone tutorial steps: credited with the player's earlier uses of that drone (the ones that just unlocked,
    # and, at a drone use, any already open: players who had one open before Dec 1)
    if event == "drone_use" or any(kind == "challenge" and done for kind, _c, _n, _t, done, _r in moved):
        moved += _credit_drone_steps(st, now)
    # custom
    cu = st.setdefault("custom", {})
    for m in custom_missions(now):
        per = _period(m.get("repeat", "once"), now)
        rec = cu.get(m["id"])
        if rec is None or rec.get("period") != per:
            rec = cu[m["id"]] = {"period": per, "count": 0, "done": False}
        if rec["done"]:
            continue
        n = _matches(m, event, info)
        if not n:
            continue
        rec["count"] += n
        reward = {}
        target = m["count"]
        if rec["count"] >= target:
            rec["done"] = True
            reward = _custom_reward(st, m)
            _log(st, f"mission {m.get('title', m['id'])} done")
        moved.append(("custom", m["id"], min(rec["count"], target), target, rec["done"], reward))
    # Vacation Homework ("Complete 10 Achievements or Contracts"): every
    # challenge and daily mission finished just now counts once
    finished = sum(1 for kind, _c, _n, _t, done, _r in moved if done and kind in ("daily", "challenge"))
    if finished and event != CHALLENGE_DONE:
        moved += record(st, CHALLENGE_DONE, {"n": finished}, now)
    return moved


CHALLENGE_DONE = "challenge_done"     # an internal event: n challenges / daily missions just finished


def _drone_key(c: dict) -> tuple:
    return (c.get("action"), tuple(sorted(int(g) for g in c.get("guns") or [])), int(c.get("weapon_category", -1)))


def _is_drone_tutorial(c: dict) -> bool:
    """A drone tutorial step: a "tactical" drone_use challenge, not the head of its chain, whose step before it is
    another drone (Crawler > Blade > Escort ...). (Dec 1: one achievement, then "God Wills It IV",
    "Metal Teeth IV", "Caution! Do not feed! IV" in a row) a drone's own tier chain (Use a Hydra 50 / 150 / 400
    times) is the same drone at every step and already counts each use: it was credited too, with the drone's whole
    count at every tier, so every tier finished at once."""
    if c.get("action") != "drone_use" or c.get("category") != "tactical" or c.get("basic"):
        return False
    prev = _chain_prev().get(c.get("index"))
    return prev is not None and _drone_key(prev) != _drone_key(c)


def _chain_prev() -> dict:
    """challenge index -> the step before it in its chain (cached per loaded data)"""
    chal = data().get("_challenges", {})
    cache = _CHAIN_PREV.get("v")
    if cache is None or cache[0] is not chal:
        prev = {}
        for x in chal.values():
            n = x.get("next", 0)
            if n and n > 0:
                prev[n] = x
        cache = _CHAIN_PREV["v"] = (chal, prev)
    return cache[1]


_CHAIN_PREV: dict = {}


def _drone_uses(st: dict, c: dict) -> int:
    """How often the player has used c's drone, as far as the challenges know: the longest count of a chain that
    starts at a head step (counted from its first use) with the same drone, its finished steps' targets plus the
    open step's count (each step of a chain counts from 0 once the one before is done)."""
    chal = data().get("_challenges", {})
    ch = st.get("challenges") or {}
    done, counts = set(ch.get("done", [])), ch.get("count") or {}
    key, best = _drone_key(c), 0
    for head in chal.values():
        if not head.get("basic") or head.get("category") != "tactical" or _drone_key(head) != key:
            continue
        total, idx, seen = 0, head["index"], set()
        while idx and idx > 0 and idx in chal and idx not in seen:
            seen.add(idx)
            if idx in done:
                total += int(chal[idx]["count"])
                idx = chal[idx].get("next", 0)
            else:
                total += int(counts.get(str(idx), 0))
                break
        best = max(best, total)
    # and Records > Drones: the calls of each of the step's drones (st "drone_rec", kept since Oct 26)
    rec = st.get("drone_rec") or {}
    try:
        calls = sum(int((rec.get(str(int(g))) or {}).get("calls", 0) or 0) for g in c.get("guns") or [])
    except (TypeError, ValueError, AttributeError):
        calls = 0
    return max(best, calls)


def _credit_drone_steps(st: dict, now: float | None = None) -> list:
    """Open drone tutorial steps get the player's earlier uses of their drone; the ones that reach their target
    finish now (paid as any challenge), and so may the steps they unlock. Returns the moved rows as record()."""
    if not settings().get("drone_tutorial_credit", 1):
        return []
    chal = data().get("_challenges", {})
    ch = st.setdefault("challenges", {"count": {}, "done": []})
    ch.setdefault("count", {})
    moved = []
    for _ in range(10):                   # a chain is at most 5 steps; each pass can finish one per chain
        changed = False
        for cid in active_challenges(st):
            c = chal[cid]
            if not _is_drone_tutorial(c):
                continue
            uses = _drone_uses(st, c)
            cur = int(ch["count"].get(str(cid), 0))
            if uses <= cur:
                continue
            cnt = ch["count"][str(cid)] = min(uses, int(c["count"]))
            reward, fin = {}, cnt >= c["count"]
            if fin:
                ch["done"].append(cid)
                ch.setdefault("done_at", {})[str(cid)] = int(now or time.time())
                reward = _pay_challenge(st, c, SOURCE_CHALLENGE, now)
                _log(st, f"challenge {c['name']} done (earlier drone uses)")
                changed = True
            moved.append(("challenge", cid, cnt, c["count"], fin, reward))
        if not changed:
            break
    return moved


def _pay_challenge(st: dict, c: dict, source: int = SOURCE_CHALLENGE, now: float | None = None) -> dict:
    """A finished challenge's reward goods go to Storage; its XP straight on."""
    got = {}
    rewards = list(c.get("reward", []))
    if c.get("category") == EVENT_CATEGORY:
        swap = event_reward_swap(c.get("index"))      # (xmas_event) the window's goods in place of the game's
        if swap is not None:
            rewards = swap
    if timed_on():          # its rental rewards (event challenges' 1-7 day items), Dec 17 
        rewards += list((data().get("timed_challenge_rewards") or {}).get(str(c.get("index"))) or [])
    for goods in rewards:
        e = to_storage(st, goods, source, now)
        if e is not None:
            got.setdefault("storage", []).append(e["suid"])
    if c.get("reward_exp"):
        got["levels"] = add_xp(st, c["reward_exp"])
    chips = challenge_chips(c)
    if chips:
        st["chips"] = int(st.get("chips", 0)) + chips
        got["chips"] = chips
    return got


def challenge_chips(c: dict) -> int:
    """Chips for a finished challenge (Oct 25 vote: chips from achievements
    and challenges): a daily mission a flat amount; a challenge by its step
    in its chain (Mastery I 5 ... Mastery V 50)."""
    s = settings()
    if c.get("category") == EVENT_CATEGORY:
        return 0                     # (xmas_event) the game's event rows paid their goods alone
    if str(c.get("category", "")).startswith("daily"):
        return max(0, int(s.get("chips_daily", 0)))
    tiers = s.get("chips_chain") or []
    if not tiers:
        return 0
    step = data().get("_chain_step", {}).get(c.get("index"), 1)
    return max(0, int(tiers[min(step, len(tiers)) - 1]))


def missions_view(st: dict, now: float | None = None) -> dict:
    """What the player is working on, for the launcher's Missions panel."""
    chal = data().get("_challenges", {})
    dl = _refresh_daily(st, now)
    positions = data().get("positions") or {}

    def reward_of(c):
        out = {}
        for goods in c.get("reward", []):
            g = data().get("goods", {}).get(str(goods)) or {}
            boxlike = g.get("kind") == "item" and positions and str(g.get("item")) not in positions
            if g.get("kind") == "gp":
                out["gp"] = out.get("gp", 0) + int(g.get("amount", 0))
            elif g.get("kind") == "box" or boxlike:
                box = settings()["box_gp"].get(str(goods), settings()["default_box_gp"])
                out["gp"] = out.get("gp", 0) + int(box)
            elif g.get("kind") == "item":
                out.setdefault("items", []).append(g.get("item"))
        if c.get("reward_exp"):
            out["xp"] = int(c["reward_exp"])
        return out
    daily = [{"id": cid, "name": chal[cid].get("desc") or chal[cid].get("title") or chal[cid]["name"],
              "repeat": "daily", "reward": reward_of(chal[cid]),
              "count": min(dl["count"].get(str(cid), 0), chal[cid]["count"]),
              "target": chal[cid]["count"], "done": cid in dl["done"]} for cid in dl["ids"] if cid in chal]
    cu = st.get("custom", {})
    custom = []
    for m in custom_missions(now):
        per = _period(m.get("repeat", "once"), now)
        rec = cu.get(m["id"]) if (cu.get(m["id"]) or {}).get("period") == per else None
        target = m["count"]
        custom.append({"id": m["id"], "title": m.get("title", m["id"]), "repeat": m.get("repeat", "once"),
                       "count": min((rec or {}).get("count", 0), target), "target": target,
                       "done": bool((rec or {}).get("done")), "reward": m.get("reward") or {}})
    return {"daily": daily, "custom": custom, "wallet": wallet(st)}


# ---------------------------------------------------------------- grants
# Chips and GP given to an account by hand (Oct 26, the owner): grants.json next to this file,
# {"grants": [{"id", "account", "chips", "gp", "xp", "why"}]}. Each is paid once
# (its id is kept in the state's "grants"), on the main server, the next
# time the account's progress is read or changed.
GRANTS_PATH = os.path.join(HERE, "grants.json")
_GRANTS = {"mtime": None, "rows": []}


def grants() -> list:
    try:
        mtime = os.path.getmtime(GRANTS_PATH)
    except OSError:
        return []
    if _GRANTS["mtime"] != mtime:
        try:
            with open(GRANTS_PATH, encoding="utf-8") as fh:
                rows = json.load(fh).get("grants") or []
        except (OSError, ValueError, AttributeError):
            rows = []
        _GRANTS.update(mtime=mtime, rows=[g for g in rows if isinstance(g, dict) and g.get("id")])
    return _GRANTS["rows"]


def _grants_for(account_id: int) -> list:
    out = []
    for g in grants():
        try:
            if int(g.get("account")) == int(account_id):
                out.append(g)
        except (TypeError, ValueError):
            continue
    return out


def _live(store: Store) -> bool:
    """Grants go to the server's own store only (not a test's, or a copy)."""
    return os.path.abspath(store.path) == os.path.abspath(STATE_PATH) and not store.readonly


def pay_grants(st: dict, account_id: int) -> list:
    """Pay this account's grants not paid yet; their ids."""
    rows = _grants_for(account_id)
    if not rows:
        return []
    done = st.setdefault("grants", [])
    paid = []
    for g in rows:
        if g["id"] in done:
            continue
        chips, gp = max(0, int(g.get("chips") or 0)), max(0, int(g.get("gp") or 0))
        xp = max(0, int(g.get("xp") or 0))
        st["chips"] = int(st.get("chips", 0)) + chips
        st["gp"] = int(st.get("gp", 0)) + gp
        if xp:
            # XP as a match gives it: each level reached files its reward in
            # Storage (Nov 16, the owner's pick: the lost rewards given back)
            add_xp(st, xp)
        done.append(g["id"])
        _log(st, f"grant {g['id']}: {chips} chips, {gp} GP" + (f", {xp} XP" if xp else ""))
        paid.append(g["id"])
    return paid


def _grants_due(account_id: int, store: Store) -> bool:
    rows = _grants_for(account_id) if _live(store) else []
    if not rows:
        return False
    with _lock:
        cur = store.get(account_id, create=False)
    done = set((cur or {}).get("grants") or [])
    return cur is not None and any(g["id"] not in done for g in rows)


# ---------------------------------------------------------------- one call per change
def update(account_id: int, fn, store: Store | None = None):
    """Run fn on a copy of the account's state under the lock; keep and save
    the copy only if fn and the save both succeed (a half-done change is
    never kept). Each kept change bumps state["rev"], so a regional server
    can tell an older copy from a newer one. Returns fn's result."""
    store = store or STORE
    with _lock:
        cur = store.get(account_id)
        work = json.loads(json.dumps(cur))
        swapped = []
        if _live(store):
            pay_grants(work, account_id)
            swapped = item_swaps(work)
        out = fn(work)
        if _live(store):
            _karambit_new(work)
        work["rev"] = int(work.get("rev", 0)) + 1
        store.put(account_id, work)
        try:
            store.save()
        except Exception:
            store.put(account_id, cur)
            raise
        for one in swapped:
            if ON_ITEM_SWAP is not None:
                try:
                    ON_ITEM_SWAP(account_id, one)
                except Exception:
                    pass
        return out


def _swaps_due(account_id: int, store: Store) -> bool:
    if not _live(store):
        return False
    with _lock:
        cur = store.get(account_id, create=False)
        return cur is not None and bool(_item_swaps_due(cur))


def peek(account_id: int, store: Store | None = None) -> dict:
    store = store or STORE
    if _grants_due(account_id, store) or _swaps_due(account_id, store):
        try:
            update(account_id, lambda st: None, store)
        except Exception:
            pass                    # paid on the next read or change
    with _lock:
        st = store.get(account_id, create=False)
        if st is None:
            # (Dec 24, security audit) looking at an account number that isn't there made it one, about 4 KB in the file for
            # good: a new account's progress is shown, and kept from its first change on
            st = new_state()
            st["aid"] = int(account_id)
        return json.loads(json.dumps(st))


# ---------------------------------------------------------------- career record
# Per account, for the profile's record view and the results screen's point
# log (records.py builds the messages): totals per game mode and per map, and
# the last RECENT_KEEP matches of each mode. Until Oct 24 every player saw
# the recorded player's record instead (122,100 kills in 4,562 matches).
RECENT_KEEP = 10
MAX_MATCH_SECONDS = 4 * 3600
RECORD_SUMS = ("kills", "deaths", "assists", "headshots", "matches", "wins", "seconds")


def _count(value, top: int) -> int:
    try:
        return max(0, min(int(value), top))
    except (TypeError, ValueError):
        return 0


def add_record(st: dict, mode, mp, won: bool, kills: int = 0, deaths: int = 0, assists: int = 0,
               headshots: int = 0, seconds: int = 0, xp: int = 0, gp: int = 0) -> None:
    """Count one finished match in the account's record."""
    one = {"kills": kills, "deaths": deaths, "assists": assists, "headshots": headshots,
           "matches": 1, "wins": 1 if won else 0, "seconds": seconds}
    rec = st.setdefault("record", {})
    for table, key in (("modes", mode), ("maps", mp)):
        try:
            key = int(key)
        except (TypeError, ValueError):
            continue
        row = rec.setdefault(table, {}).setdefault(str(key), {})
        for k in RECORD_SUMS:
            row[k] = int(row.get(k, 0)) + int(one[k])
        row["most_kills"] = max(int(row.get("most_kills", 0)), kills)
        row["best_kdr"] = max(float(row.get("best_kdr", 0.0)), round(kills / max(1, deaths), 4))
        # the Duel's VS screen shows the winning streak (login_flow.vs_record)
        row["win_streak"] = int(row.get("win_streak", 0)) + 1 if won else 0
        row["lose_streak"] = 0 if won else int(row.get("lose_streak", 0)) + 1
    try:
        recent = rec.setdefault("recent", {}).setdefault(str(int(mode)), [])
    except (TypeError, ValueError):
        return
    rec["last_mode"] = int(mode)
    recent.append([kills, deaths, int(gp), int(xp)])
    del recent[:-RECENT_KEEP]


def record_totals(rows=None, st: dict | None = None) -> dict:
    """All of these record rows added up (most kills and best K/D: the top);
    with st, the account's rows per mode."""
    if rows is None:
        rows = ((st or {}).get("record") or {}).get("modes", {}).values()
    out = {k: 0 for k in RECORD_SUMS}
    out.update(most_kills=0, best_kdr=0.0)
    for row in rows:
        for k in RECORD_SUMS:
            out[k] += int(row.get(k, 0))
        out["most_kills"] = max(out["most_kills"], int(row.get("most_kills", 0)))
        out["best_kdr"] = max(out["best_kdr"], float(row.get("best_kdr", 0.0)))
    return out


# The Ranking screen's plain Ranking tab (Dec 17): every account with a finished match, by
# level (then XP) or by kills, from the main server's store. The rows are worked out at most once a minute
# (BOARD_SECONDS); NAME_OF (set by login_flow on the main server) gives the callsigns of the rows sent.
BOARD_SECONDS = 60.0
NAME_OF = globals().get("NAME_OF")          # kept through a hot reload of this module
_BOARD_MEMO: dict = {}


def _board_rows(now: float | None = None) -> list:
    now = time.monotonic() if now is None else float(now)
    hit = _BOARD_MEMO.get("rows")
    if hit is not None and now - hit[0] < BOARD_SECONDS:
        return hit[1]
    rows = []
    for key, st in list(STORE._load().get("accounts", {}).items()):
        try:
            t = record_totals(st=st)
            if int(t.get("matches", 0)) <= 0:
                continue
            xp = int(st.get("xp", 0) or 0)
            rows.append((int(key), {"level": level_for(xp), "xp": xp,
                                    **{k: int(t.get(k, 0)) for k in ("kills", "deaths", "assists", "matches",
                                                                      "wins")}}))
        except (TypeError, ValueError, RuntimeError, AttributeError):
            continue                     # a state being changed right now, or not a state: left out this time
    _BOARD_MEMO["rows"] = (now, rows)
    return rows


@shared("progress")
def player_board(limit: int = 100, order: str = "level") -> list:
    """[(place, account, row)] for the Ranking tab: row level, xp, kills, deaths, assists, matches, wins, name.
    order "level" (level, then XP, then kills) or "kills" (kills, then level)."""
    rows = _board_rows()
    if order == "kills":
        rows = sorted(rows, key=lambda ar: (-ar[1]["kills"], -ar[1]["level"], -ar[1]["xp"], ar[0]))
    else:
        rows = sorted(rows, key=lambda ar: (-ar[1]["level"], -ar[1]["xp"], -ar[1]["kills"], ar[0]))
    out = []
    for i, (aid, row) in enumerate(rows[:max(0, int(limit))]):
        row = dict(row)
        if NAME_OF is not None:
            try:
                row["name"] = NAME_OF(aid) or ""
            except Exception:
                row["name"] = ""
        out.append((i + 1, aid, row))
    return out


def apply_match(st: dict, args: dict) -> dict:
    """One finished match: XP and GP by the mode's numbers, level rewards,
    and the match's events toward missions."""
    mode, mp, won = int(args.get("mode", 1)), args.get("map"), bool(args.get("won"))
    if timed_on():
        ended = expire_timed(st)             # ended rentals off the list (owned_items already leaves them out)
        # (Dec 18) kept as ended, as the sign-in's sweep keeps them (login_day): the lobby after the
        # match sends a rental that ran out in it again with state 4 (login_flow.new_items_for); swept here without a
        # trace, it never did. match_settings "timed_ended_kept" (default on; false = as before)
        if ended and _match_settings().get("timed_ended_kept", True) is not False:
            st.setdefault("timed_ended", []).extend(i for i in ended if i not in st.get("timed_ended", []))
    xp, gp = match_reward(mode, int(args.get("score", 0)), won)
    # the boosts running (Oct 27): on top of the match's own XP and GP
    boost = active_boosts(st)
    xp_bonus = int(xp * boost.get("exp", 0) / 100)
    gp_bonus = int(gp * boost.get("gp", 0) / 100)
    xp, gp = xp + xp_bonus, gp + gp_bonus
    level0 = level_for(int(st.get("xp", 0)))
    items0 = owned_items(st)
    stored0 = {e["suid"] for e in st.get("storage", [])}
    st["gp"] = int(st.get("gp", 0)) + gp
    levels = add_xp(st, xp)
    moved = []
    s = settings()
    wexp: dict = {}
    plain: dict = {}             # the same without the skins' bonus: the results show that part apart (login_flow.view_stats)
    # the modes that give their XP and GP only: no events toward
    # missions, no weapon exp, no match toward challenges
    bare = mode in set(s.get("xp_gp_only_modes") or [])
    for ev in ([] if bare else (args.get("events") or [])[:5000]):
        if isinstance(ev, (list, tuple)) and len(ev) == 2 and isinstance(ev[1], dict):
            moved += record(st, str(ev[0]), ev[1])
            gun = ev[1].get("gun")
            if ev[0] == "kill" and isinstance(gun, int) and str(gun) in data().get("weapon_levels", {}):
                gain = s["weapon_xp_kill"] + (s["weapon_xp_headshot"] if ev[1].get("headshot") else 0)
                # the skin's weapon EXP bonus (Oct 27, the owner)
                plain[gun] = plain.get(gun, 0) + gain
                gain = gain * (100 + skin_wexp_bonus(ev[1].get("skin"))) / 100
                wexp[gun] = wexp.get(gun, 0) + gain
            elif (ev[0] == "destroy_drone" and isinstance(gun, int) and s["weapon_xp_drone"] > 0
                    and str(gun) in data().get("weapon_levels", {})):
                wexp[gun] = wexp.get(gun, 0) + s["weapon_xp_drone"]
                plain[gun] = plain.get(gun, 0) + s["weapon_xp_drone"]
    weapons = {}
    for gun, gain in sorted(wexp.items()):
        gain = int(round(gain * float(s["weapon_xp_rate"])))
        before, after = add_weapon_exp(st, gun, gain)
        weapons[str(gun)] = {"exp": weapon_exp(st, gun), "gain": gain, "level_before": before, "level": after,
                             "bonus": max(0, gain - int(round(plain.get(gun, 0) * float(s["weapon_xp_rate"]))))}
        if after > before:
            _log(st, f"gun {gun} weapon level {after}")
    if not bare:
        moved += record(st, "match", {"mode": mode, "map": mp, "won": won,
                                      "mvp_team": bool(args.get("mvp_team")), "party": bool(args.get("party"))})
    events = [ev for ev in (args.get("events") or [])[:5000]
              if isinstance(ev, (list, tuple)) and len(ev) == 2 and isinstance(ev[1], dict)]
    kill_events = [ev[1] for ev in events if ev[0] == "kill"]
    add_record(st, mode, mp, won,
               kills=_count(args["kills"], 999) if "kills" in args else len(kill_events),
               deaths=_count(args.get("deaths"), 999),
               assists=sum(1 for ev in events if ev[0] == "assist"),
               headshots=sum(1 for i in kill_events if i.get("headshot")),
               seconds=_count(args.get("seconds"), MAX_MATCH_SECONDS), xp=xp, gp=gp)
    playtime = add_playtime(st, args.get("seconds", 0))
    rec_guns = _weaponrec.merge(st, args.get("weapon_stats")) if _weaponrec is not None else []
    rec_drones = _weaponrec.merge_drones(st, args.get("drone_stats")) if _weaponrec is not None else []
    bp = add_pass_points(st, int(round(xp * float(s["pass_point_rate"]) * (100 + boost.get("bp", 0)) / 100)))
    _log(st, f"match: {'won' if won else 'lost'} mode {mode}, +{xp} XP, +{gp} GP"
         + (f" (boosts +{xp_bonus} XP, +{gp_bonus} GP)" if xp_bonus or gp_bonus else ""))
    return {"xp": xp, "gp": gp, "xp_bonus": xp_bonus, "gp_bonus": gp_bonus, "boosts": boost,
            "level_before": level0, "level": level_for(int(st["xp"])),
            "level_rewards": levels, "missions": [list(m) for m in moved if m[4] or m[2]],
            "weapons": weapons, "new_items": sorted(owned_items(st) - items0),
            "storage": [e for e in st.get("storage", []) if e["suid"] not in stored0],
            "weapon_rec_guns": rec_guns, "drone_rec_drones": rec_drones, "playtime": playtime,
            "pass": {k: bp.get(k) for k in ("op", "gain", "points", "reached_before", "reached", "next_pass")}}


# A hot reload keeps the accounts in memory (STORE._doc above), so a new
# FRESH_START that arrives that way is applied here, once everything above
# is defined. A fresh process applies it on its first load (Store._load).
if (STORE._doc is not None and not STORE.read_only and STORE.path == STATE_PATH
        and STORE._doc.get("season") != FRESH_START):
    with _lock:
        STORE._fresh_start()
