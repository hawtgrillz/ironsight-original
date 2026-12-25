# GunGame (game mode 55): protocol spec from the official replays

On with match_settings `"gungame": true`, as in the settings that come with the server; without it Quick
Play and custom rooms play GunGame as Free For All (sightline_dev/gungame.py, gungame_sets.json, the hooks in
login_flow.py and bots.py; built Oct 25). Since Oct 29 the loadout blocks carry the role string
(`gungame_player`) and players come back 1 s after a death by themselves (section 4). Not done
yet: skins of the same gun, and bots don't melee on the knife and Mace levels.

## Sources

Seven official GunGame recordings, each a different file (sha1 checked). Records are `u8 kind, u32 t_ms, u16 len, payload`. Kind 0 is server to client and kind 2 is client to server. Kind 4 shows up only twice, at t=0 in 25.rep: an `09 ...` and a 1792-byte `04 ...` (UpdateResource). They are not part of the match stream. No other kinds appear. UDP traffic (c7, f1 and so on) is stored under kind 0 as well.

| replay | build (header) | map | set (`f9 06`) | opening recorded | end |
|---|---|---|---|---|---|
| 25.rep | 2025-07 | 1001 | **1** | yes | a player reaches 36 at 413.6 s |
| 26.rep | 2025-07 | 1001 | **3** | yes (no own 77) | a player, 392.6 s |
| 27.rep | 2025-07 | 1017 | **0** | yes, late join (d0 elapsed 448 s) | a player, at 108 s into the recording |
| 23.rep | 2023-08 | 1007 | **1** | yes | a player, 361.7 s |
| 61.rep | 2025-08 | 1022 | (1, from the weapons) | no | the recording player wins |
| wpg/replay/04.rep | 2024-04 | 1004 | **5** | yes | the recording player wins |
| wpg/replay/06.rep | 2024-04 | 1025 | **5** | yes | the recording player wins |

The comparison set was the 12 Free For All (mode 2) replays listed in allreps.txt. There are no GunDeathMatch (mode 56) replays.

The rules below were checked against a decoded timeline of each recording.

Some GunGame data comes from the client's own scripts:
- `gamemode_info.xml` sets `score` = 18, `is_team_mode` off, 6 to 12 players and the maps 1001, 1004, 1007, 1009, 1017, 1022, 1024 and 1025.
- `gamemode_gg.lua` holds the six 18-weapon sets and their attachments. It also sets 600 s, a 1 s respawn delay, a 5 s forced respawn, 3 s of spawn protection, no weapon drop, no drones and the role `gungame_player`.
- The localization strings are "Kill the enemy in order to upgrade your weapon. Win by reaching the final level.", "Gun LVL", "Next Weapon" and "Kill an enemy with a knife (+2)".

---

## 0. What differs from Free For All

In the counts below, GG is the average over the 7 GunGame replays and FFA the average over the 12 FFA replays.

1. **`f9 06 <u32 set>`** is sent once in the opening. It appears in 6 of 6 GunGame replays that recorded the opening and in 0 of 12 FFA replays.
2. **Every loadout block** (in 77, af, bd and 8d) holds only the player's current GunGame weapon, plus their own knife and the fixed slot-9 entry. The block tail carries the role string `gungame_player`, which is empty in FFA.
3. **On every kill** the server sends **UpdateTeamScore `3e`**. Its field `c` is the leader's level, `floor(max points / 2)`. FFA sends no 3e at all; the GunGame replays have 1062 3e for 1063 KillPlayer messages.
4. **On a level-up** the server sends **AddPlayerWeapon `b5`** with the next weapon, then **`f9 03 <entity> <slot>`**, both before the `ae`. b5 averages 85 per GG replay against 12 in FFA; f9 averages 239 against 2.
5. The KillPlayer `ae` killer-kills and victim-kills bytes carry the **GunGame points**: 2 points per level, 36 to win.
6. Every respawn (bd/8d) is followed by `f9 03 <new entity> <slot>`.
7. There are no kill drops and no weapon drops in the 2023 and 2025 builds. The 2024 replays 04 and 06 still have `b1 06` ammo drops. There are no drones (no c9 or d2, except a few in one replay).
8. The end of the match uses the same messages as FFA: `3b 0e`, then `3b 10`, then `51`, where 51 names the winner.

---

## 1. Weapon set

- **How the client learns the set:** `f9 06 <u32 set>` (6 bytes total), sent in the opening right after `f9 0a`.
  - Opening order in a fresh match (25.rep): `77, af/c3..., 93, c0, b1, fa, d0, c3, 3b 07, f9 0a, f9 06, 48, ...`
  - Late join (27.rep): `... d0, c3, ba, f9 0a, f9 06, 48` (no 3b 07).
- **Evidence:** in every replay the value matches the weapon in the blocks.
  - 25.rep sends `f9 06 01000000`, and every block starts on AUG A3 (base 12, item 105) with sight 3006. That is set 1, level 1.
  - 26.rep sends 3 and starts on K2C 112 with 3001.
  - 27.rep sends 0 and starts on QBZ95 122 with 3007.
  - 23.rep sends 1 and starts on base 12 with 3006.
  - 04.rep and 06.rep send 5 and start on base 32 (M5i) with 3006.
- **Client handler** (ironsight.exe, f9 dispatcher at 0x140317e00, jump table at 0x14031853c, case 6 at 0x140318146): it reads a u32 and, if the client loaded any sets, stores it at `[game+0x90]`. There is **no range check**, so send only 0 to 5.
  - The GunGame HUD reads `sets[[game+0x90]]`, the list built from `gungame_mode_weapons_N` in gamemode_gg.lua.
  - If f9 06 is missing, the HUD shows set 0 (presumably), whatever the server hands out.
- **Choosing the set:** the server picks one per match. The 7 matches used 1, 3, 0, 1, 1, 5, 5. No pattern can be seen, so pick at random from 0 to 5.
- The weapon tables must be the client's own (gamemode_gg.lua, also used by gamemode_gdm.lua). For each level, use `gungame_mode_weapons_<set>[level]` with `gungame_mode_attaches_<set>[level]` (0 means no attachment). Look the items up in item_list.xml to get the gun base index and the item slot:
  - most weapons are item slot 0;
  - pistols and shotgun sidearms are slot 1, for example set 1 levels 16 to 18 are Jackhammer, M1911 and Px4;
  - the Mace is slot 4 (set 0 level 18);
  - the Ballistic Shield (2016, base 209) comes with a slot-12 sidearm (2017, base 210).

## 2. Rules (all checked against the replays)

- **Points and levels.**
  - Each player has GunGame points `p`, from 0 to 36, which are their **Kills** on the scoreboard.
  - The weapon level is `L = p // 2` (0-based), so the weapon is `weapons[set][L]`. **Two points per level.**
  - Checks:
    - 1115 of 1115 respawn blocks carry `weapons[set][p // 2]`.
    - b5 was sent **if and only if** `new_p // 2 > old_p // 2` and `new_p < 36`, with weapon index `new_p // 2`. This held for 533 of 533 level-ups and 426 of 426 kills without one.
  - The client HUD does the same calculation: it reads the Kills counter at character+0xC7A and shifts it right by 1 (the GunGame HUD code around 0x14019a3f0 and 0x14019ae00).
- **Kill:** the killer gets **+1**. The victim's points do not change, except after a knife kill.
- **Leader bonus:** the killer gets **+2** (exactly one level) when **the victim is ranked #1 and the victim's level is higher than the killer's** (`p_victim // 2 > p_killer // 2`).
  - Rank #1 means the most points, with ties broken by fewer deaths. Deaths are counted from KillPlayer, starting from the AddPlayer stats.
  - In the three replays where every player's points are known (25, 27 and 23), this predicts 357 of 357 +1 kills and 51 of 52 +2 kills. The one miss is in 25.rep at record 2010: the leader had 2 points and 0 deaths, the killer had 1, and the kill gave +1.
  - In 26, 61, 04 and 06 the rule only looks wrong where some players' points were unknown (no AddPlayer, or the recording started late).
  - No +2 ever happens when the victim's level is not higher. A +2 never reaches 36 by itself, because no one can be above the last level.
  - The bonus carries no special KillPlayer kind or RewardInfo reason. The cd reasons and points are the same as on +1 kills.
- **Knife kill** (KillPlayer weapon is a melee base: 197 karambit, 204, 208, 215, 218, 238, 240, 241, or Mace 214):
  - the **victim loses 2 points** (one level), seen in 31 of 31 knife kills where the victim's points were known;
  - one of those went from 2 to 0 (04.rep, record 2696), so the value is presumably floored at 0, but no knife kill on a victim with 0 or 1 point was recorded to confirm it;
  - the killer gets the normal +1, or +2 under the leader rule (27.rep, record 2811: 30 to 32 while the victim went 33 to 31);
  - knife kills count at the last level too: 04.rep ends 34 to 35 to 36 on two knife kills.
  - The demotion only shows in the KillPlayer victim-kills byte and in the victim's next respawn block. **No message is sent to the victim at the time.**
- **Object or world deaths.**
  - A kill with weapon 0xFFFF, kind 0x0C (object kill) and flags 0x8 counts +1 for the killer. This happened twice.
  - A map hazard death (killer 0, killer-kills byte 0xFF, flags 0x40, 23.rep record 8671 after ActTrigger "death1") changes nobody's points and has **no 3e**.
- **Win:** reaching **36 points** (2 × gamemode_info `score` 18), that is getting 2 kills with the level-18 weapon. All 7 matches ended this way, between 364 and 518 s, before the 600 s limit.

## 3. Message layouts (GunGame use)

All layouts are little-endian. A ref is `u16 base, u16 item, u64 uid`, with `FFFF` meaning empty. A weapon entry is a ref, then `u8 has_parts`, then five part refs if has_parts is 1.

**ExtGamePacket f9 06**: SetGunGameSet. `f9 06 <u32 set 0..5>`, 6 bytes, sent once in the opening.

**ExtGamePacket f9 03**: GunGame weapon slot. `f9 03 <u32 entity> <u8 slot>`, 7 bytes, broadcast.
- The client handler (0x140317fee) clears weapon slots 0 to 3 of that character, **except `slot`**.
- This is how the old slot-0 gun disappears when the new weapon is a slot-1 pistol (`slot` = 1), or when it is the Mace (`slot` = 4 clears all of 0 to 3).
- Values seen: 00 in 1492 messages, 01 in 138 (slot-1 levels), 04 in 11 (the Mace, set 0 level 18).
- Sent right after every b5 level-up and after every bd/8d respawn, with the new entity.

**AddPlayerWeapon b5** (the same layout as a pickup): `b5 <u32 entity> <u8 item slot> <weapon entry> <u16 magazine> <u16 reserve>`, broadcast.
- uid is 0. The parts list is the GunGame attachment in part 0 with the other four empty (has_parts 1), or has_parts 0 when the level has no attachment. That gives 43 or 23 bytes.
- Magazine is `gun_info.magazine_full`. Reserve is `maxammo - magazine_full`. Seen pairs: G36C 30/90, P90 50/100, PKP 75/150, M240 100/100, Blaser 5/15, M1911 7/21, Px4 13/26, Jackhammer 10/20, shield 0/0, Mace 0/0.
- Example from 25.rep, record 1613, the own player going to level 2 of set 1:
  `b5 63020000 00 0300 6600 0000000000000000 01 0800 bb0b 0000000000000000 ffff ffff ffff ffff 1e00 5a00`
  This is G36C (base 3, item 102) with ACOG (base 8, item 3003), 30/90 ammo.
- **Ballistic Shield level:** two b5 messages, first the slot-12 sidearm, then the shield, then f9 03 with slot 0 (26.rep, record 31864):
  `b5 <e> 0c d200 e107 0..0 00 0700 1500` (2017, 7/21), then `b5 <e> 00 d100 e007 0..0 00 0000 0000` (2016), then `f9 03 <e> 00`.
- **Mace level** (27.rep, record 7452): `b5 2b060000 04 d600 827d 0000000000000000 00 0000 0000`, then `f9 03 2b060000 04`.
- **Skins:** with `skin_loadout_change = "true"`, a player who owns a skin of the level's gun (same base) gets the skin's item index. The same goes for an attachment skin with the same part base: for example item 32348 Surveillance G36C for base 3, or 30250 / 23062 / 32993 Quickshot skins for base 3. This happened in 18 b5 messages, always with the same base.
- **Older builds:** in the 2023 and 2024 replays (23, 04, 06) the item index is sent as `FFFF` and only the base is filled.

**UpdateTeamScore 3e** (25 bytes): `3e <u16 h1> <u16 h2> <u32 a=0> <u32 b=0> <u32 c> <8 x 00>`, broadcast.
- `c` is the **highest weapon level index of any player** after this kill (`floor(max p / 2)`, from 0 to 18). It is 18 on the winning kill. This held for 658 of 658 in the five replays where every player's points are known (25, 27, 23, 61, 06). The only mismatches are in 26 and 04, where some players' points were unknown.
- h1 and h2 differ per match: 0x0019/0x0026 (25, 26, 27), 0x002e/0x0024 (23), 0x0027/0x0026 (61), 0x0008/0x0003 (04), 0x0040/0x0003 (06). The TDM replays use 0x0001 or 0x0038 with 0x0026. Their meaning is unknown and they do not look GunGame-specific.
- Sent on every kill by a player, but not on a world death and **not at EnterGame** (27.rep late join: the first 3e came with the first kill).

**KillPlayer ae** (same layout as TDM and FFA): `ae 00 <u32 killer> <u32 victim> <u16 weapon base> <u16 0> <u32 flags> <u16 kind> <u32 killer2> <u32 obj> <u32 time> 01 <u8 n> n×<u32 assist> <u8 killer kills> <u8 victim kills> <u8 chain>`
- The killer-kills byte is the killer's **points after the kill**. The victim-kills byte is the victim's **points after the kill**, already including the −2 of a knife kill.
- The u16 after the weapon was 0 in all 570 decoded GunGame KillPlayer messages (ours sends 1).
- The last byte was 1 to 5 (1 in 485, 2 in 71, 3 in 9, 4 in 4, 5 in 1). It appears to be a kill-chain count, the same as in other modes.
- The 2023 build (23.rep) has no last byte (36 bytes instead of 37).
- Kinds and RewardInfo work as in FFA (0x1, 0x3–0x7, 0xa, 0xc, 0xe–0x10, plus 0x8000 for a headshot).

**Loadout block** (in 77 at offset 23, af, `bd <old> 01 <new>` at offset 10, `8d 00 <ent>` at offset 6):
- Head byte 2 (FFA team).
- Weapons:
  - slot 0 or slot 1 holds the current GunGame weapon (by item slot), with its attachment as part 0 and uid 0;
  - slot 4 holds the **player's own knife** from their loadout, and is replaced by the Mace on set 0 level 18;
  - slot 9 holds the usual `[0, FFFF, 0]`;
  - slot 12 holds the shield sidearm (base 210, item FFFF) on the shield level;
  - nothing else: no secondary, no grenades, no skills.
- **Tail:** `f32 hp 100, f32, vec3 position, f32, ..., u8 0, u8 n, n ASCII bytes "gungame_player", u8 0`.
  - In FFA, n is 0.
  - Mode 61 uses `team_sniper_player` the same way.
  - The role string is **u8 length plus single-byte characters**. `login_flow.parse_loadout_block` skips `2*n` bytes, so it would misparse any block with a role. It is harmless only while n is 0.
- In 77, the own player starts on level 1, `weapons[set][0]` (late joiners too: 27.rep).
- In af, other players carry their current GunGame weapon. The stats after the block are `u16 account level, u16 kills (= GunGame points), u16 deaths, u16 assists, ...`, which is how a late joiner learns the others' points (27.rep: a player's stats say 32 and their first kill shows 33).

**FinishGame 51**: `51 <u32 0> <u32 0> <u8 2> <u32 winner player id> <u8 result>`.
- The winner is the player who reached 36 (7 of 7).
- The result byte was 0 when the recording player finished 1st (61, 04, 06) or 3rd (25), and 1 when they finished 4th (26, and 23 where they tied for 3rd on 30 points and 20 deaths) or 6th (27). It looks like 0 means a podium finish (top 3) and 1 means a loss.

**GameModeInfo d0**: the same as FFA except the mode byte, `d0 37 c0270900(600000 ms) ...`.

## 4. Message order

**Kill** (one burst, same millisecond), measured over about 1060 kills:
```
c3 <victim pid>                    ExecuteSkill, no skills
ad <victim pid> ...                ContributionPoint (missing in the 2024 replays)
[cd 09000000 <kind> ...]           RewardInfo, only to the killer's own client
ad <killer pid> ...
c3 <killer pid>
3e ... c = leader level            every kill
[b5 <killer> <slot> <next weapon>] only on a level-up (for the shield level: b5 slot 12, then b5 slot 0)
[f9 03 <killer> <slot>]            only on a level-up
ae <KillPlayer>                    killer-kills = new points, victim-kills = victim's new points
```
The most common bursts were:
- `c3 ad ad c3 3e b5 f903`: 239
- `c3 ad ad c3 3e`: 202
- `c3 c3 3e (b5 f903)` in the 2024 replays: 208

The killer's client switches to the new weapon at once with `85 <slot> 12040000` (0x0412; spawn draws use 0x0414). The server relays it as `85 <ent> <slot> 12040000` with a 9c, as for any weapon change. **For bots the server must send that 85 itself.**

**Respawn**, about 1.0 to 1.25 s after death. Of 913 respawns of other players, 772 came at that delay and the maximum was 5 s (force_respawn). The 2023 and 2024 clients asked with C 8d (23, 04, 06: 74 requests for 75 own respawns); the 2025-07 ones never did (25, 26, 27: 53 own respawns at 1.0 s, no 8d), and neither does the final client on our servers, so the server brings players back at respawn_delay by itself (Oct 29: the death screen said 1 s, the respawn came at 5 s).
- With the role string the client draws the level's slot after a respawn (`85 01 1404` on the slot-1 levels in 04, 06 and 23); without it, it drew slot 0 and held nothing on those levels (Oct 29, the M1014 and Python levels).
```
own client only: 8d 00 <new ent> <block>
everyone:        bd <old ent> 01 <new ent> <block>    block = weapons[set][p//2] + knife + role
                 c3 <pid>
                 ba <new ent> b80b0000                 3 s protection; "ba <ent> 0" once they fire
                 [d2 ...]                              only in the one drone-era replay
                 f9 03 <new ent> <slot>
                 93 <pid>
```

**Win** (25.rep, records 38648 to 38700):
- `c3 v, ad v, ad k, c3 k, 3e (c = 0x12), ae (killer-kills 0x24 = 36)` with no b5,
- then `3b 0e` in the same millisecond,
- `3b 10` 265 ms later,
- `51 0000000000000000 02 d2ac0800 00` 492 ms after the kill,
- then the usual b7, 06, ac 11, d9, 29, de, 28, db.

## 5. The GunGame HUD (hudgg)

- The HUD (hud_gg_view.gfx, `HudGGView`: InitHud, GunGameModeSetValue, SetTeamScore, tf_weapon_name, tf_next_weapon_des, mc_gauge_my, mc_gauge_enemy, mc_1st, max_team_score) is filled client-side.
  - Own level is the own Kills counter `>> 1`.
  - The 1st-place gauge comes from the other players' Kills counters. The client appears to sort players by them.
  - The weapon names and the next weapon come from `sets[f9 06 value][level + 1]`.
  - The client plays `interface/mode/gungame/up`, `.../down` and `.../top` sounds when those values change.
- So the server feeds the HUD only through `f9 06`, the KillPlayer killer-kills and victim-kills bytes (which must be the GunGame points, including the knife demotion), and the AddPlayer kills stat for late joiners.
- 3e `c` duplicates the leader level. How the client uses it was not traced, so send it anyway as the official server did.

## 6. Scoring and match end

- **Limit:** 36 points, 2 per weapon for 18 weapons, from `score` 18 in gamemode_info.xml.
- **Timer:** 600 000 ms (in d0) and `game_wait_buffer_time` 20 s.
- **Timeout:** `winning_rule_for_timeout = "score"`, so most points presumably wins. No replay timed out.
- **Scoreboard and score:** `tab_score_type = "ffa"`. The ContributionPoint `ad` score and the RewardInfo `cd` points work as in FFA (100 per kill, 125 for revenge or a 3-streak shutdown, 150, 200). Kills show the GunGame points.
- **Results:** `51` gives the winner (the player who reached 36) and the per-recipient result byte (see section 3). The rest of the end flow is the same as FFA.

## 7. Implementing it on our server

1. Stop mapping 55 to 2 in `STAND_IN_MODES` (login_flow.py). Send mode 0x37 in the 77 and d0 messages and run FFA teams (team 2).
2. At match start, pick a set from 0 to 5, load `gungame_mode_weapons_N` and `gungame_mode_attaches_N` from gamemode_gg.lua, and send `f9 06 <set>` after `f9 0a` in the opening.
3. Keep `p`, the points, per player. Build every loadout block (77, af, bd, 8d) with `weapons[set][p//2]` in its item slot (attachment as part 0, uid 0), the player's own knife in slot 4 (the Mace on set 0 level 18), slot 9 as usual, slot 12 on the shield level, and the role string `gungame_player`. Fix the role-length parsing first.
4. On a kill, with the victim ranked #1 by (points desc, deaths asc):
   ```
   bonus = 2 if (victim is #1 and p_v//2 > p_k//2) else 1
   p_k = min(p_k + bonus, 36)
   if melee weapon: p_v = max(p_v - 2, 0)
   ```
   Send the burst in section 4: 3e with `c` = max(p)//2, then b5 and f9 03 if `p_k//2` went up and `p_k` < 36, then ae with the new killer and victim points. For bots, also send `85 <ent> <slot> 0x0412`.
   - World deaths change nothing and send no 3e.
   - When `p_k` reaches 36, end the match: `3b 0e`, then about 0.27 s later `3b 10` and `51` with the winner's player id.
5. After each respawn, send `f9 03 <new ent> <slot of the current weapon>` (after ba).
6. AddPlayer stats: set the kills field to `p`. Do not send the recorded 3e at EnterGame in this mode, or send a=b=0 and c=leader level.
7. Optional:
   - give each player the skin of the same gun base (and the attachment skin of the same part base) if they own one;
   - no kill drops (2023/2025 behaviour);
   - spawn protection 3 s, respawn after 1 s on request and forced at 5 s (already set by the mode rules).
8. Bots need the same progression: their bd blocks and the gun they shoot (damage, ae weapon base) must follow `weapons[set][p//2]`.

## 8. What could not be determined

- **The +2 rule** fits 408 of 409 kills. The one miss (25.rep record 2010) is unexplained. The tie-break after deaths is unknown.
- **What the 3e header words h1/h2 mean**, and how the client uses `c`.
- **Which loadout supplies skins** under skin_loadout_change: only the substituted items were visible.
- **Below 0 on a knife kill:** no victim with 0 or 1 point was knifed.
- **Time limit:** not seen. Presumably most points wins, and the result byte meaning (podium) is inferred from 7 matches.
- **How the server picked the set:** probably random.
- **f9 01 `<ent> <u32 0x3b/0x3c>`**, which appears in 26, 04 and 06 and is also sent by the client, is not GunGame-specific (looks like an emote or ping relay).
- **GunDeathMatch (56):** no replays. Its HUD code reads the Kills counter without halving it, which suggests 1 kill per level there, but this is unverified.
