# Custom rooms other players can join (Oct 25)

On with match_settings `"custom_rooms": true`, as in the settings that come with the server
(sightline_dev/custom_rooms.py and the room_* functions in login_flow.py; built on Oct 25).

With the switch off nothing changes: Create Match makes a room only its creator is in, and the
Custom Match list stays empty.

## What players get with the switch on

- **The list.** Custom Match shows every open room: number, name, mode, map, players / max,
  who may join, when it was made, a lock when it has a password, and a "playing" icon once its
  match has started. Refresh asks again.
- **Joining.** Double-click a room. The joiner sees the room and its players; the others see the
  newcomer arrive. A wrong password gets the game's "The password you entered is incorrect.", a
  room that has closed "The match is no longer available to join." (GameMessage 1f codes 0x1b
  and 0x21), a full or party-only room a whisper from "Server" saying why; then the list again.
- **Who may join.** "Everyone" rooms are open. "Friends only" and "Invited players only" rooms
  take the room master's party, and a "Friends only" room their friends too (`"room_friends_join"`).
- **Teams and Ready.** A team change or Ready shows for everyone in the room. The teams picked
  there are the teams in the match.
- **Start.** The room master's Start takes everyone in the room into the match, on the room's
  map and mode (unless a match is already being played; then they join that one, as Quick
  Play does). Someone joining a room whose match is under way goes straight into it.
- **Leaving.** Back, Quick Match, making another room or quitting the game takes a player out.
  If the master leaves, the next player becomes master. An empty room closes. After the match
  everyone is back in the room (`"room_back_after_match"`; without it in the lobby, and the room closes).

## Messages (from ironsight.exe and its UI files)

Client to server:

| Op | Name | Body |
|----|------|------|
| 37 | RoomList | (empty), sent when the list opens and on Refresh (0x14016d210) |
| 31 | EnterRoom | u32 room, u32 key (the list record's u32 at +0xc), wstr8 password (0x14016e630) |
| 30 | CreateRoom | wstr8 name, u8 max players, u32 score, u8 mode, u32 map, wstr8 password, u32 who may join, string region, settings block (0x14016e26e) |
| 39 | ChangeRoomSetting | as CreateRoom from the mode on (the password is a wstr8 there too) |
| 3c | UserSetting | `3c 00 <team>` team change, `3c 01 <1/0>` Ready (0x140173400, 0x140174680) |
| 50 | StartGame | the room's Start button |

Server to client:

| Op | Name | Body |
|----|------|------|
| 37 | RoomList | records back to back: u32 room, u8 mode, u8 status, u32 key, u32 who may join, wstr8 name, u32 map, u8 players, u8 max players, u32 score, u8 locked, u64 created (unix time), u32 (read, not kept). Rooms on a map the client does not know are skipped (0x14016d765) |
| 31 | EnterRoom | u32 room, u8 mode, wstr8 name, u32 map, u8 status, u8 max players, u32 score, wstr8 password, u32 who may join, settings block (0x14026cf10). There is no result code: a refused join gets no 31 |
| 33 / 3d | AddUser / UserList | one user record / several (login_flow._room_user) |
| 34 | RemoveUser | wstr8 name |
| 38 | RoomMaster | wstr8 name |
| 3c | UserSetting | `3c 00 <team> <name>`, or `3c 01` then (u8 state, wstr8 name) pairs: state bit 0 ready, bit 1 master. Official: `3c 02 03 "playerabcde"` (0x1401044a0) |

The list record matches the official one byte for byte (tests/test_room_join.py): ChangeRoomInfo
3a in 41.rep is `18002600 01 0a 01000000 03000000 "PlayerHL's Room" e9030000
03 0c 64000000 01 982a866800000000 00000000` (room 0x260018, Team Deathmatch, map 1001, 3 of
12 players, score 100, locked, made 2025-07-27).

The list screen (custom_list_view.gfx, CustomListView.AddRoomList) treats status 1 as waiting
(ROOMSTAT_READY) and shows the "playing" icon for anything else. Who may join: 1 Friends only,
2 Invited players only, 3 Everyone (texts gfx0001689-1691).

## What a two-account test has to settle

- That the list shows the room and a double-click opens it on the second account, with the
  right map in the room panel.
- That team changes and Ready show on both screens.
- That the master's Start loads both accounts into the same match, on the teams picked.
- What the client sends after a custom match (if it is not LeaveRoom 32, rooms may stay listed
  as "playing" until their players log out; the list drops rooms whose players are gone, and
  closes a started room after 3 hours).
- The list updates when it is opened or refreshed: the server does not push AddRoom 35 / RemoveRoom 36 /
  ChangeRoomInfo 3a.
