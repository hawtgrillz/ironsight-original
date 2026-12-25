# Parties: what the game client expects (research notes, Oct 25)

On with match_settings `"parties": true`, as in the settings that come with the server
(sightline_dev/parties.py; built on Oct 25). The notes below come from the game client
(ironsight.exe) and the official recordings.

With the switch off the server answers none of the party messages, and inviting someone does nothing.

## Messages the client sends

| Op | Name | Body | Sent from |
|----|------|------|-----------|
| e2 | RequestInviteParty | u32 player id, string name | friend list, user info, lobby list (4 places) |
| e3 | ResponseInviteParty | u16 answer, u32 inviter's id | the invite popup (0x140169b90) |
| e6 | RequestLeavePartyUser | (leave) | party panel (0x1401d90e0) |
| e9 | ChangePartyMaster | new leader | party panel (0x1401d9360) |
| ee | ExpulsionParty | member to kick | party panel |

## Messages the client reads

All of these are in the lobby dispatcher at 0x1402d6862, except e2 and e3.

| Op | Name | Body (as the parser reads it) | What the game does |
|----|------|------------------------------|--------------------|
| e2 | (invite arrives) | wstr8 inviter name (up to 33), u32 inviter id, u32, wstr8 (up to 66) | Shows "Agent %s invited you to a Party." with accept and decline (0x1402df80e) |
| e3 | (answer to the inviter) | u16 result, wstr8 name, u32 id | Official 0x5__16.rep: `e3 0000 08 "P1AY." bb2e0600` |
| e7 | EnterParty | u16 | Clears the party list and sets the in-party flags (0x1402d74a7) |
| e4 | EnterPartyUser | wstr8 name, u32 id, wstr8 clan, u32, u16 | Adds a member |
| f4 | ChangePartyUserInfo | same layout as e4 | Updates a member. Official: `f4 "player8k" d6122e00 "ClanName" 03000000 3200` |
| e5 | LeavePartyUserInfo | u32 id (official adds the name) | A member left |
| ee | ExpulsionParty | u32 id | A member was kicked |
| e9 | ChangePartyMaster | u32 id | "Agent %s is now the Party leader." |
| ea | LeaveParty | (empty) | You are out of the party |
| f6 | PartyInfo | u8, u8 (then u32 / u8 pairs) | Official: `f6 01 01` at every lobby entry |

## The first version (built on Oct 25; notes from before it)

The server runs one match at a time and everyone goes into it. So the useful part of a party is
being on the same team, and having the party panel show who is in it.

1. **Invite.** e2 from A (target id) → send B `e2 <A name> <A id> 0 ""`.
2. **Answer.** e3 from B → send A `e3 <answer> <B name> <B id>`. If B accepted, record the party
   {leader A, members A, B} and send both `e7 0000`, then one e4 per other member, then `f6 01 01`.
3. **Leave or kick.** Send the others e5 or ee with the id, and send the one who left `ea`.
4. **Teams.** When a party member joins the match, put them on the leader's team if it has room.

## Formats confirmed in the client code

- Strings are a u8 byte length followed by UTF-16LE text. Official example:
  `e3 0000 08 "P1AY" bb2e0600` is result 0, name "P1AY", id 0x06bb2e.
- Invite popup: `e2 <wstr8 inviter name> <u32 inviter id> <u32 0> <wstr8 "">`. The id is the one
  the popup sends back.
- Answers from the popup: `e3 7527 <u32 inviter id>` means accept (0x2775, sent after the
  "Cannot join - Already in a Party." check at 0x1401678e0). `e3 7627 <id>` means decline
  (0x2776, 0x140167e40).

## What a two-account test has to settle

- How a player picks someone to invite. The client invites from the friend list (61), user info
  (6c) and the lobby user list (3d), and the server fills all three by now.
- Whether `e7` has to come before or after the e4 members, and what its u16 means.
- What a member's client does when only the leader starts Quick Match. It may block the member's
  own Quick Match button, in which case the server has to send the member into the match.
- Custom rooms other players can join were built separately (docs/custom_rooms.md), behind
  their own switch, `"custom_rooms": true`.
