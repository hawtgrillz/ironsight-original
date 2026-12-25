# Ranked (Oct 25)

On with match_settings `"ranked": true`, as in the settings that come with the server
(sightline_dev/ratings.py, `_rate_finished_match` in login_flow.py; built on Oct 25). Ratings are kept in
data/ratings.json on the main server; a regional server's matches are rated
there too (sightline_dev/shared.py), so there is one rating and one /top board for both.

## What players get with the switch on

- **A rating for every player**, starting at 1200. With the settings that come with the server it moves after a
  **Ranked Match** with at least five real players a side (`"rated_modes"`, `"ranked_min_real"`). Duel and the modes
  with a leaderboard of their own (the sniper, pistol, shotgun, crossbow and rocket ones) keep separate ratings. Bots do
  not count, and neither does a draw. Without `"rated_modes"` every team match with real players on both sides counts.
- **Elo with the official settings** from the game's own script (elo_system_config.lua):
  start 1200, K 32, and K grows by 5% for each further win or loss in a row (2.5% in the first
  10 matches, the official placement value), up to a run of 5. A player's rating moves against
  the other side's average.
- **Where it shows**: the Ranked Match panel in the lobby, the Ranking screen and View Info. A chat line after each rated
  match ("Ranked: 1200 -> 1216 (+16), Gold 3") is ours and off here (`"rating_lines"`).
- **Tiers**: the game's own (below, "the game's own numbers").
- **Leaving** a Ranked Match keeps you from searching for one for 30 minutes (`"ranked_leave_ban_min"`).

## What the game has for ranked (notes of October)

Written before the game's own ranked screens worked here; they do now.

- **Ranking board** (ranking_view.gfx, `RankingView`): tabs Clan Match, Ranking battle, Duel
  Mode and Ranking (texts mode000035, mode000036, gfx0001808, gfx0000818), a season picker
  (SetSeasonList), my row and the list (SetRankData: 8 text columns and a country).
  Requests: `4e 00 <u32> <u32> <u32> <u32> <u8>`, `4e 01` (empty), `4e 02 <wstr8 name>
  <u32>` (search), `4e 04 <u32> <u32> <u32>`, `4e 05 <u32>`. Replies go to the ranking scene
  (0x1402df090): `4e 01` and `4e 05` (u32 first) through 0x1401f63f0; `4e 03 <u8 kind>
  <u32> <u32> <u32 count>` then count rows of u32, 3 wstr8, 10 u32 (kind 2) or another row
  layout (other kinds). The table text is built at 0x1401f3f50 (win rate, "Win", "Lost",
  "%d / %d", "%.2f").
- **Ranked Match queue** (the lobby's Ranked Match screen, 0x1401cd8df): season, rewards,
  maps, max players, "vs" team sizes, party, SetMatchUserCount / SetSearching. Server
  messages RankMatch 4d have 15 sub-ops (0x1402de430); the client sends `4d 08 <u8>`.
  Official 01.rep has `4d 0b` 14 times during a match.
- **Elo settings** (elo_system_config.lua): placement 1200, K 32, streak K 0.05 (0.025 in
  placement), matchmaking search 12 tries with a 100-point gap, team search 5 tries, and party
  rating multipliers 1, 1.2, 1.25, 1.3, 1.35, 1.4 for parties of 1 to 6.

## Dec 17: what is on now, and what ironsight.exe says

On since Dec 17 (`"ranked": true`; the chat commands `/rank` and `/top` need `"ranked_commands": true`, which is not
set in the settings that come with the server):

- Ratings move after rated team matches and after the **Ranked Match** itself (48, Search and Destroy's rules,
  by rounds won).
- **View Info** shows the player's ranked place, rating and rated matches.
- **Ranking screen**: the Ranked Match tab lists the ratings (place, rating, K/D, KDA, win rate, matches) plus
  the player's own row; the Clan Match tab lists the clans that fought a clan battle, by rank points, with
  wins and losses. (Later: Duel and the mode tabs list their own ratings too.)
- **Clan battles** move both clans' rank points (start 1200, K 32, the game's Elo settings).

Read from ironsight.exe (Dec 17, Ghidra):

- `4e 00 <u32 from> <u32 to> <u32 mode> <u32 season> <u8 want my row>` (0x1401f5fb0): tabs Clan Match 35,
  Ranked Match 48, Duel 50, a mode byte, Ranking 254; 20 rows a page. Also `4e 04 <u32 from> <u32 to> <u32>`,
  `4e 02 <u32>`, `4e 05 <u32>`, `4e 01`.
- Reply `4e 03 <u8 kind> <u32> <u32 key> <u32 count>` + rows (0x1402df090): kind 0 the list, kind 2 the
  player's own row for season `key`. Row: u32 id, wstr8 callsign (34 chars max), wstr8 clan (66), wstr8 country
  (6), f32 score, u32 place, u32 kills, u32 deaths, u32 assists, u32 matches, u32 wins, u16, u16, u16. The
  string reader (0x1404a8120) takes a u8 byte length, then UTF-16; its limit is in characters.
- RankMatch `4d` from the server (0x1402de430): 01 `<u8 mode slot> <u8 popup> <u8>` shows the ranked matching
  screen (ShowPrivateRankingMatching); 02 `<f32 rating> <u32> <u32> <u32 games> <u32> <u8> <u64>` the player's
  ranked panel (0x1401cedb0: placement games, tier from the rating); 04 stops; 05 `<u32>` SetMatchUserCount;
  0b `<u32>`; 0f 16 bytes. The client sends `4d 08 <u8>` once a second while matching.
- The game's ranked tables (script.wpg): rank_season.xml (seasons 1-17 for clanmatch, rankmatch and duelmatch;
  the first Clan Match seasons open 20:00-24:00), rank_reward.xml (tiers by rank points: Bronze 1-999, Silver
  1,000, Gold 2,000, Platinum 3,000, Diamond 4,000, Legend 5,000+, one reward item each).
- gamemode_info.xml: Clan Match (35) is 5 v 5, parties of exactly 5, level 30 to unlock, random maps 1001,
  1005, 1006, 1014, 1017, 1011, 1020, 1025, 1028, played with Search and Destroy Classic's rules (random_mode 59).
  Ranked Match (48) is 5 v 5 solo, level 25.

The ranked panel (4d 02), both queue screens, seasons and tier rewards came later, see below.

## Dec 17 (later): the game's own numbers, seasons, Quick Play

- **Grades and tiers** (game_config.lua): Bronze 0, Silver 500, Gold 1000, Platinum 1500, Diamond 2000, Master 2500;
  each grade has five tiers 100 apart (5 lowest, 1 highest). The start, 1200, is Gold 3. Placement: 5 matches.
  The whispers, /rank and /top show "Gold 3".
- **Ranked panel**: the lobby sends RankMatch 4d 02 (f32 rating, u32, u32, u32 matches, u32 place, u8, u64).
- **Quick Play**: a Ranked Match search plays the Ranked Match (match_settings quick_raw_modes has 48; needs ranked).
- **Seasons**: season 18 from 2026-12-17, 90 days each (match_settings ranked_season). At a season's end everyone who
  played a rated match in it gets the season dog tag of their grade (85090001-85140001) in Storage, once.
- **Daily contracts**: the Ranked Match ones (daily_d-f; "play 6" gives the Ranked Match Supply Box 96243001) can
  be drawn; the settings that come with the server use all six.
- **Clan points** (game_config.lua ranking_*): start 0, a win +20, a loss 0 / 4 / 8 / 12 / 16 / 20 by grade, never
  below 0. Clan battles count in Search and Destroy rooms too. The Clan Match reward boxes (95543001, 95553001) open
  from Storage. The Clan Match queue (`"clan_match_queue"`: parties of five from one clan) and its rewards came later.
