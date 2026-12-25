# What ironsight.exe calls in EOSSDK-Win64-Shipping.dll

Copyright (C) 2026 the contributors of this project, AGPL-3.0-only

Read from the machine code of `ironsight.exe`, SHA-256
`bcb600328a1aac579913c9e1878efed2cf3c5add541aa9ddfa0ef696b5e23a1b`, loaded at 0x140000000.
All addresses are in that file. "+8" means 8 bytes behind the start of a structure.

**How sure is this?** Offsets, versions and the game's reaction to answers are read directly
from the code. Names of structure members are the usual public EOS names; the game itself
only shows positions. Lines marked *(notes)* come from the project's own notes about recorded
runs, not from the program.

The game imports 36 functions through its ordinary import table, all by name. It has no
delayed import of this library, and the names do not occur anywhere else in the file, so it
does not look any of them up at run time.

## 1. Start: 0x14012D730, called from 0x1402228ED

| Call at | Function | What the game passes | What it does with the answer |
|---|---|---|---|
| 14012D79C | `EOS_Initialize` | 0x48 bytes, version 4; +0x20 "Ironsight", +0x28 "1.0", rest 0 | not 0: start fails |
| 14012D7B1 | `EOS_Logging_SetCallback` | the game's function 14012CF20 | not 0: start fails |
| 14012D8BA | `EOS_Logging_SetLogLevel` | category 0x7FFFFFFF, level 500 by default (setting `eac_log_level`) | ignored |
| 14034BF41 | `EOS_IntegratedPlatform_CreateIntegratedPlatformOptionsContainer` | version 1, address of a null pointer | ignored |
| 14034BF51 | `EOS_Platform_Create` | 0x90 bytes, version 14, see below | null: start fails |
| 14034BF67 | `EOS_IntegratedPlatformOptionsContainer_Release` | the container | only called if it is not null |
| 14012D963 | `EOS_Platform_GetAuthInterface` | platform | stored |
| 14012D974 | `EOS_Platform_GetConnectInterface` | platform | stored |
| 140222901 | `EOS_Platform_GetAntiCheatClientInterface` | platform | null: start fails |

"Start fails" means 0x140223864: a window "EasyAntiCheat API Init Failed!", then the end.

Between the log level and the platform the game starts Steam's library and asks Steam for a
ticket named `epiconlineservices`. If Steam is not running it only writes a line into its log.

`EOS_Platform_Create` (built in 0x14034B830): +0x10 product, +0x18 sandbox, +0x20 client id,
+0x28 client secret, +0x30 "is a server" = 0, +0x38 encryption key, +0x50 deployment,
+0x58 flags = 0x70, +0x60 the user's temp folder, +0x68 time budget = 0, +0x70 voice = null,
+0x78 the container. The stand-in reads none of it.

## 2. Every frame: 0x14022771D

`EOS_Platform_Tick(platform)`, right after Steam's `SteamAPI_RunCallbacks`.

## 3. Only with a ticket from Steam

1. 0x14034C280 receives the ticket. `EOS_ByteArray_ToString(bytes, count, out, &size)` at
   14034C332, with room for 2 x count + 1 characters in a 32 bit number.
2. The game posts an event to itself (0x14034C580, 0x14012D1A0), which ends in 0x14034B3D0.
   `EOS_Connect_Login` at 14034B489: options 0x18 bytes, version 2, +8 credentials, +0x10 null.
   Credentials 0x18 bytes, version 1, +8 the ticket as text, +0x10 type 18 (Steam ticket).
   Own pointer: the game's sign-in object. Callback: 0x14034A0C0.
3. The callback reads +0 result (32 bits), +8 own pointer, +0x10 user, +0x18 continuance.
   - Result 0: `EOS_ProductUserId_ToString` with room for 0x21 = 33 characters. The text is
     written into the sign-in object at +0x38, and the log says "ProductUserId saved ...".
   - Result 3: `EOS_Connect_CreateUser` (14034A3B1), callback 0x14034A510, same form.
   - Anything else: `EOS_EResult_ToString`, one line in the log.

*(notes)* In 11 of 14 recorded runs Steam was not running, and the game was played without
this step.

## 4. Only if the game's server sends message 0xD5: 0x1402E0FA0

In this order. A flag (8, at +0x298) keeps it from happening twice; where the game clears it was
not looked up.

1. The game first sends two bytes, `70 03`, to the server.
2. `EOS_ProductUserId_FromString` with the text kept in step 3. **Without Steam it is empty.**
3. `EOS_Connect_CopyIdToken` (14034AD90): version 1, +8 user. Not 0: the game writes *two*
   lines ("Failed to copy Connect ID token", "Failed to get Connect ID Token!") and stops
   here. With 0 it would read the token text at +0x10 of the result and release it.
4. `EOS_AntiCheatClient_AddNotifyMessageToServer` (1402E11DD): version 1, callback
   0x14012DD90. The answer is a 64 bit number; 0: it stops here.
5. `EOS_AntiCheatClient_BeginSession` (1402E1208): 0x18 bytes, version 3, +8 user, +0x10 mode
   1. Not 0: the handler is removed again and it stops.
6. With 0 it sends `6F 02`, a length, the user id text and the token text (0x14012D9B0).

The stand-in answers "no" in step 3. Even with a wrong answer there, step 4 would stop it.

Related: a server message 0x6F with sub-type 1 goes to
`EOS_AntiCheatClient_ReceiveMessageFromServer` (through 0x14012E100, call at 14012E028; version 1, +4 length, +8 data; the
answer is ignored). The game copies that message into 0x1000 bytes without checking its length
(0x14012E18D). A server should never send a longer one.

*(notes)* The project's server never sends 0xD5.

## 5. In the program, but nothing on a fan server starts it: 0x14034B3D0

Reached only through internal events of an Epic account sign-in. There is no
`EOS_Auth_Login` among the imports, so the game cannot begin one by itself.

| Call at | Function | Note |
|---|---|---|
| 14034B6B0, 14034B6E3 | `EOS_Auth_CopyUserAuthToken` | version 1; with 0 it reads the text at +0x20 |
| 14034B6BF, 14034B751 | `EOS_Auth_Token_Release` | |
| 14034B746 | `EOS_Connect_Login` | type 0, callback 0x14034B2A0 |
| 14034B7DE | `EOS_Auth_LinkAccount` | version 1, +8 continuance, +0x10 null; callback 0x14034A930 |
| 14034B55B | `EOS_Auth_Logout` | version 1, +8 account; callback 0x14034AFF0 |
| 14034AFD1 | `EOS_Auth_DeletePersistentAuth` | version 2, +8 null; the callback 0x1400ADF10 is empty |
| 14034A982..14034A9A5 | `EOS_Auth_GetLoggedInAccountsCount`, `...AccountByIndex`, `EOS_Auth_GetLoginStatus` | results not used |
| 14034B392..14034B3B1 | `EOS_Connect_GetLoggedInUsersCount`, `...UserByIndex`, `EOS_Connect_GetLoginStatus` | results not used |
| 14034B094 | `EOS_EpicAccountId_ToString` | room for 33; not 0: "ERROR" is logged |
| 14034AAB7 | `EOS_EResult_IsOperationComplete` | 0 would mean "keep waiting" |
| 14034B322 | `EOS_Connect_CreateUser` | version 1, +8 continuance; callback 0x14034B340 |

## 6. End: 0x140223E51

Only if a session had begun: `EOS_AntiCheatClient_RemoveNotifyMessageToServer` and
`EOS_AntiCheatClient_EndSession` (version 1). The game never calls a general shutdown and does
not import one.

## 7. Texts, tokens, hosts

- `EOS_EResult_ToString` is used without a check for null in all six places.
- The user id goes only to the places above. The game's sign-in to its own server does not use
  any value from this library, as far as could be found: a search for readers of the object that
holds the sign-in found only the functions named here.
- None of the 36 functions gets or returns a network address. The game does not redirect or
  check hosts through this library.
