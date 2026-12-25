# Clans (Oct 25)

On with match_settings `"clans": true`, as in the settings that come with the server
(sightline_dev/clans.py and clan_msg in login_flow.py; built on Oct 25). Clans are kept in data/clans.json on the main server. A regional server
uses the same clans: each clan call there is a request to the main server
(sightline_dev/shared.py, the region API's `POST /shared`), so a clan made on one server is there on the other.
What each server still does alone: who is online (a member on the other server shows as
offline) and the messages to its own players (Invite to Clan finds names on the same
server). While the main server can't be reached, a regional one keeps the last clan answers for the
lobby and clan actions say "Clans can't be reached right now".

With the switch off nothing changes: the Clan screen shows "Why not join a Clan?" and its
buttons do nothing.

## What players get with the switch on

- **Create Clan:** name (4 to 16 letters and numbers, checked by the game), summary, who may
  join and a mark. The creator is the leader. Creating a clan costs nothing.
- **Your clan in the lobby:** the Clan screen shows the clan, its leader, summary, wins and
  losses, and the member list with who is in the lobby, matching or playing, and when the
  others were last on.
- **Invite to Clan** from a player's name menu: they get "<clan> Clan sent you an
  invitation" and can accept or decline. Joining shows "<name> has joined the Clan." to the
  members.
- **Leave Clan.** For the leader the button is **Disband Clan**: everyone is out.
- **Member menu (leader):** officer or member grade, make someone the leader (the old leader
  becomes an officer), expel (leaders and officers; nobody expels the leader).
- **Manage Clan (leader):** name, summary, who may join, mark.
- **Clan notice:** goes to the members online as a whisper from "[Clan] <name>".
- **Clan tag:** the clan name shows next to the player in custom room lists and the party
  panel.
- **Search Clan:** lists the clans whose name holds the text (all of them for an empty search),
  biggest first.
- Refusals use the game's own messages: name in use, already in a clan, not in a clan, not
  enough authority, already invited, no invitation, agent doesn't exist, clan full (50).
- **Clan battles** (with `"custom_rooms": true` too): a custom room whose players all come
  from exactly two clans plays clan against clan when the room master presses Start. The
  master's clan is EDEN, the other NAF, whatever teams were picked in the room, and everyone
  gets a whisper "Clan battle: <clan> vs <clan>". At the end the winning clan gets a win and
  the other a loss, shown on the Clan screen. Team modes only (Team Deathmatch and its
  variants, Secure Point, Capture the Flag, Search and Destroy).

Since December also: clan news (`"clan_news"`), clan EXP and levels (`"clan_exp"`: the numbers are ours, no file has
them), rank points, and the Clan Match queue with its seasons (`"clan_match_queue"`, `"clan_season_rewards"`).

## Messages (from ironsight.exe)

ClanInfo is opcode 6a with a sub-op byte. wstr8 = u8 byte length + UTF-16LE; the limits are
bytes with the terminator (34 = 16 characters).

Client to server:

| Sub-op | What | Body | Sent from |
|----|------|------|-----------|
| 00 | Create Clan | wstr8 name, wstr8 summary, u32 who may join, u32 mark | 0x14015d4e0 (after the name checks at 0x1401e5af0) |
| 01 | Leave / Disband Clan | (empty) | the Yes of the confirm popup, 0x1401e6640 |
| 04 | Search Clan | wstr8 text, u16, u16 | 0x14015b7d0 (every 3 s at most) |
| 05 | Manage Clan | wstr8 name, u32 who may join, wstr8 summary, u32 mark | 0x14015d6c0 |
| 06 | Clan notice | wstr8 text | 0x1401e59b0 |
| 0c | Grade | u32 member, u32 grade | member menu 0x14015bb60 (cases 2 / 3: officer 1, member 0) |
| 0e | Expel | u32 member, wstr8 name | Yes of popup 0x12, 0x14015dab0 |
| 0f | Invite to Clan | wstr8 name | user menus, lobby chat name menu |
| 10 | Answer an invitation | u32 clan, wstr8 clan name, u8 1 accept / 0 decline | 0x1401678e0 / 0x140167e40 |
| 11 | Kick | u32 member, wstr8 name | member menu 0x14015bb60 case 4 (an officer's 3rd item). Read as "make leader" until Nov 20 (a player: Kick made the kicked member the leader) |
| 2c | Make leader | u32 member | the Yes of "Would you like to [transfer] clan leadership?" (member menu case 6, popup handler 0x1409be048) |
| 2c | ? | u32 | 0x1401e9620 (a list popup) |

Server to client (lobby parser 0x1402db620, Clan screen 0x14015cf40):

| Sub-op | What | Body |
|----|------|------|
| 00 / 02 | Clan created / your clan | u32 clan, wstr8 name (66), u32, wstr8 leader (34), u32 exp, u16 level, u16, u32, u32 rank points, u32 losses, u32 wins, u32 who may join, wstr8 summary (258), u32 mark, u64 created |
| 01 | Someone is out | u32 clan, u32 account (0x1402db7d9): your own account clears your clan (0x1400e97e0); another takes that member off the list (0x1400eaf40). We sent 0 until Oct 25, so a player who left kept seeing the clan |
| 03 | Members | u32 clan, u16 count, then u32 account, wstr8 name, u32 grade (2 leader), u16 level, u32, u64 last seen, u32 state (0 offline, 1 lobby, 2 matching, 3 playing), u64, u32, u32, u32 |
| 05 | Clan changed | u32 clan, wstr8 name, u32 who may join, wstr8 summary, u32 mark |
| 0a / 0b / 0c | A member's state / level / grade | u32 clan, u32 account, u32 state / u16 level / u32 grade |
| 0e | Joined | u32 clan, a member record without its last three u32 |
| 0f | Invitation | u32 clan, wstr8 clan name |
| 04 | Search Clan list | records back to back: u32 clan, wstr8 name, u32, wstr8 leader, u32 exp, u16 level, u32, u32 rank points, u16, u16 members, u32 who may join, wstr8 summary, u32 mark, u64 created; clan 0 ends it (0x1400eafa0) |

Official example: `6a 0a 713c0000 d1362300 02000000` (254 in the recordings): a member of clan
0x3c71 started matching.

GameMessage 1f (u16 code, then a wstr8 for some) is the game's notice box (0x1402b7850). Codes
found: 0x01 "Agent %s doesn't exist.", 0x1b "The password you entered is incorrect.", 0x21
"The match is no longer available to join.", 0x64 "This name is already in use.", 0x66 "You
are currently not part of any Clan.", 0x69 "Cannot join - Already in a Clan.", 0x6e "Clan
names are limited to 16 alphanumeric characters.", 0x72 "Not enough authority.", 0x7d "[%s]
has reached max. capacity.", 0x7e "User is already invited to the Clan.", 0x7f "You did not
receive an invitation." Custom rooms use 0x1b and 0x21 for refused joins.

## What a two-account test has to settle

- That Create Clan shows the new clan on the Clan screen (6a 00).
- Where the invitation shows up: as a popup, or in the alarm list ("Check your messenger").
- That the member list, grades and Leave / Disband update both screens.
- What the u16 after the level and the u32s marked "?" are.
