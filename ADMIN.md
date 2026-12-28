# Admin guide

For the person whose PC is the server. First get it running: [Getting started](GETTING-STARTED.md).

## Give a player coins or CHIPs

Ironsight has two kinds of money:

- **GP**: the coins you earn by playing.
- **CHIP**: the rarer one, for special boxes and items.

### The easy way: double-click a file

1. **Close your server's black window**, if it's open. While it runs it keeps the players' money in its memory, so nothing can be
   given from outside. The file tells you if you forgot.
2. In the folder you extracted, double-click **Give coins or chips**.
3. You see a list of all players on your server, with what they have now.
4. Type the player's name from the first column, and press Enter.
5. Type **1** for GP or **2** for CHIP, and press Enter.
6. Type how much, and press Enter. It answers, for example:

   ```
   Gave Dave 10,000 GP; new balance 12,500 GP.
   ```

7. Type another name, or just press Enter to finish. Then start your server again. The money is there when the player signs in.

This is also the way to **see all accounts** on your server: open it, look, and press Enter.

### In the game, while the server runs

Admins can do it in the game's chat. [Become an admin](#become-an-admin) first. Then type in the **lobby's chat**:

```
!gift Dave gp 10000
!gift Dave chips 500
```

`Dave` is the player's name as you see it in the game. The game answers "Sent 10,000 GP to Dave." If the player is in the lobby, the
money is there at once.

Some more that `!gift` can do:

- an item from the store, by its name: `!gift Dave M4 ACC-M`
- an item by its number: `!gift Dave item 31476`
- `!gift` alone shows how to write it.

> The game has an old bug: if one of the lobby's buttons is marked, the space bar presses it, even while you type in the chat. If that
> happens to you, use the double-click file.

### Limits

One gift is 10,000,000 GP or 100,000 CHIP at most. Give it again for more. A player can have up to 4,000,000,000 of each. If something
isn't possible, it says so, and nothing changes.

## The settings file

Your server's rules are in one file, `match_settings.json`.

**To open it:**

1. Press the Windows key and **R** together. A small window opens.
2. Paste this and press Enter:

   ```
   notepad %LOCALAPPDATA%\IronsightOriginal\OwnServer\data\match_settings.json
   ```

Notepad opens with the file. (It is there after your server ran for the first time.)

**To change something:** change it, and save with **Ctrl+S**. The server sees it by itself, also while it runs. Rules of a match count from
the next match on.

**Be careful with the signs.** Every line has its name in quotes, a colon, the value, and a comma at the end:

```
 "bots_per_team": 6,
```

Keep the quotes and the comma. Names and texts are in quotes; numbers, `true` and `false` are not.

If the server doesn't start after a change, the black window names the line with the mistake. Can't find it? Delete
`match_settings.json`: the next start makes a new one with the original game's rules. Accounts and progress are in other files and stay.

## Become an admin

Nobody is an admin at first, not even you.

1. Make your account first: start **Play alone** once.
2. [Open the settings file](#the-settings-file).
3. The first line is a `{`. Make a new line right under it, and type this, with **your own name in the game** in place of `Dave`:

   ```
    "admins": ["Dave"],
   ```

   For two admins: `"admins": ["Dave", "Sam"],`

4. Save. It counts at once.

Now `!gift` works for you in the chat. Only make people admins whom you trust: they can give themselves anything.

## Change the rules

These lines are in the settings file already. Search for one with **Ctrl+F**, and change what stands after the colon.

| What | The line | For example |
| --- | --- | --- |
| Your server's name in the game (24 letters at most) | `"server_name": "Ironsight server"` | `"server_name": "Dave's server"` |
| Bots a side, 0 to 6 | `"bots_per_team": 6` | `"bots_per_team": 3` |
| Seconds that Quick Play waits for more players | `"standby_seconds": 15` | `"standby_seconds": 30` |
| A filter for slurs in the chat (the original had none) | `"chat_filter": false` | `"chat_filter": true` |
| How many players a Ranked Match waits for | `"ranked_need_players": 10` | `"ranked_need_players": 1` |
| Bots in Ranked Matches | `"ranked_bots": false` | `"ranked_bots": true` |

This one isn't there yet. Add it under the first `{`, like the admins line:

| What | The line |
| --- | --- |
| Nobody can make a new account any more. The ones that are there go on. | `"new_accounts": false,` |

**Everything unlocked for everybody:** find the line `"progression": {` in the file and make a new line right under it:

```
  "unlock_all_accounts": "all",
```

Every player then has every gun, attachment, skin and piece of gear that the game shows, and every gun counts as level 100, so that all its
attachments can be put on. Items that the game hides or never finished stay hidden. Some locks on the Loadout page are the game's own: a
launcher takes no attachments, and a character like Hawk wears no gear. Take the line out again and everybody has what they earned or bought before.

**For one match only** you need no file. Make a room with **Create Match**: there you choose the map, the mode, the time, the score, friendly
fire and more, as in the original game. In the room's chat, `!bots 3` sets the bots a side, from 0 to 6.

Type `!help` in the chat for the commands that everybody has.

## Forgotten password

Nobody can look a password up, but on the server's PC you can set a new one. It also works while the server runs.

1. Open the folder you extracted.
2. Click into the address bar at the top of that window, type `cmd`, and press Enter. A black window opens.
3. Type this, with the quotes, and press Enter:

   ```
   "Play alone.cmd" password
   ```

4. Type the account's name, and the new password twice. (You don't see the password while you type.)

It wants the name the player **signs in** with. If you don't know it: **Give coins or chips** shows it in the last column.

## Save, update, remove

- **Save everything** (accounts, progress, settings): close the black window. Press the Windows key and **R**, paste
  `%LOCALAPPDATA%\IronsightOriginal\OwnServer`, press Enter, and copy the folder `data` somewhere else. Keep the copy to yourself.
- **Update:** close the game, the launcher and the black window. Extract the new ZIP into a **new** folder and start the same file there
  as always. Accounts and progress stay. If you host, send your friends the new ZIP it makes.
- **Remove:** double-click **Remove Ironsight**. The game gets its own files back. It asks before it deletes the accounts.

## If something is wrong

- What the server said last is in `%LOCALAPPDATA%\IronsightOriginal\OwnServer\server.log`.
- The usual problems and what helps: [When something doesn't work](docs/local_server.md#when-something-doesnt-work).
- Still stuck? Open an issue on this project's **Issues** page, with a screenshot of the message. Read what you post first.
  **Never post** the `data` folder or the file `events.jsonl` in it: they have your players' chats and internet addresses.

## If you run the server from the source code

Everything above is for the double-click version. With the code from the repository ([By hand](docs/local_server.md#by-hand)) the
settings are in the `data` folder beside `server`, and these commands do the same. Stop the server before `gift`:

```
python server\run_server.py list-accounts
python server\run_server.py gift Dave coins 10000
python server\run_server.py gift Dave chips 500
python server\run_server.py reset-password dave newpassword
```
