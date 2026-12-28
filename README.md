# Ironsight Original: game server

Ironsight's official servers are gone. This is a server you can run yourself, on your own PC, to play the game again:
alone with bots, or with friends.

**This is a fan project. It is not affiliated with, endorsed by or supported by Wiple Games.** Ironsight, its name and
its art belong to their owners. You need your own installed copy of the game: the game itself is not in this repository,
and we can't give it to you. Steam's store page says Ironsight is no longer available there. If the game is in your Steam
library already, try to install it from the library. A folder with the game's files that you still have works too.

The ZIP under **Releases** holds changed copies of six of the game's tables, its English texts and eight of its screens.
This repository holds tables, map shapes and a few recorded server messages taken from the game. All of that is Wiple Games'
work and not under the AGPL.

The game runs here without EasyAntiCheat, the anti-cheat program of the official servers.

## What works

Quick Play and custom rooms, Team Deathmatch, Free For All, Search and Destroy, Secure Point, Capture the Flag and more,
bots, drones, levels, the store and battle passes, clans, parties and ranked. It starts with the original game's rules.
You can change them in one settings file. A Ranked Match waits for 10 players, as it did in the original;
[two lines in that file](docs/local_server.md#playing-ranked-alone-or-with-fewer-people) change it for fewer people.

**New here? Read [Getting started](GETTING-STARTED.md).** It goes step by step, and needs no knowledge of servers. The
[admin guide](ADMIN.md) shows how to give a player coins or CHIPs and how to change the rules. [Hosting for friends](HOSTING.md) is
about playing with others, in the same house or over the internet, and [Known limits](KNOWN_LIMITS.md) lists what we know doesn't work or isn't
tested.

## What's new in 2026.12.28.2

Repairs of our own server. Nothing about the game's rules has changed.

- **28 emblems and titles stay yours.** They are the rewards of achievements like Team MVP. They used to vanish from the inventory after you
  received them. If you have finished such an achievement already, its emblem or title is there again.
- **Results:** after a custom match, the page about your gun shows that match. Accuracy counts one hit for each shot that hit, also for
  shotguns.
- **Kill chains:** the banner of a very long chain counts on. It always got a 1 before.
- **Storage:** the red dot is only there when something waits for you.
- **Clans:** the clan page shows each member's level as it is now.
- **Gifts** cost what the store asks for the same thing.
- **Start of a match:** if only a spectator has loaded, the countdown waits for the players.
- **Exit** works even if the connection to the match is stuck.
- **Bots** don't stop to look around right beside the place where they start.
- **If you run a server:** one line in the settings gives everybody every item. The [admin guide](ADMIN.md#change-the-rules) shows it.

Accounts and progress stay when you [update](docs/local_server.md#updating-saving-and-removing). Server owners' own settings stay too.

## What is different from the original game

The aim is the game's last version, as the official servers ran it. These things are not the same, most of them because
nobody can wait for thousands of players or pay for anything here:

- **Bots fill the empty places.** A match starts after 15 seconds, with one player too. The official servers waited for at
  least six players, for up to a minute.
- **Nothing costs real money.** What was sold for W Coin only is not in the store. Every battle pass pays its premium
  steps too, for free. A new call sign costs 100 GP: type `!name NewName` in the lobby's chat.
- **CHIPs can't be bought.** They come from Daily Contracts, battle passes and the free CHIP box, every three days.
- **Battle passes and seasons start over.** One pass runs at a time, 90 days each, in the game's own order. Ranked and
  clan seasons are 90 days long.
- **Some numbers are our guess**, because no file or recording has them: the play time rewards, clan EXP, how often
  Snowball's boxes hold what, how long a flash or stun counts as an assist, and the 30 minutes without Ranked after
  leaving a Ranked Match.
- **The server sometimes speaks in the chat**, as "Server": when something didn't work and the game itself would say
  nothing, when a season ends, or when you type a command. `!help` lists the commands; nobody needs them to play.
- **Only a player without keys is asked for a Control type and offered the Tutorial.** The original asked with every new call sign, and
  the answer sets all keys to standard. Whoever has played Ironsight on the PC before keeps their keys.
- **The Tutorial has its end screen again.** Videos of the original show "Mission Complete!" and a page with the rewards. The
  game's last version skipped both. The page shows Lv.1 and 0 EXP, also if your level is higher: that is how the game itself does it.
- **The Collection asks for the permanent guns.** The game lists a gun several times, and some lines of the Collection named the
  listing marked "Repairable". A gun you get here without a time limit is yours for good, so those lines name the permanent one. The
  guns are the same. (Guns don't wear out here. In our recordings of official matches from 2023 to 2025 they didn't either.)
- **The store's CHIP pack page is empty.** It isn't broken: the packs were sold for W Coin.
- **The game's own small bugs are still in it.** For example, if a button of the lobby is marked, the space bar presses it, even
  while you type in the chat. In the game itself we changed only what can't work without the official servers (the W Coin pages, the
  battle passes' dates and texts, the Steam achievements, the maps of Ranked and Clan Matches), the Tutorial's end and the
  Collection as above, and two things nobody can play around: a crash when the game closes, and an empty Esc menu in the Tutorial.
- **No EasyAntiCheat**, see above.

## What it changes on your PC

The server changes nothing outside its own folder and `data`, with one small exception that
[docs/local_server.md](docs/local_server.md#by-hand) names. The launcher in the ZIP does more. It:

- changes files in the game's folder: `ironsight.exe`, one library, settings, and 15 tables, texts and screens. It keeps a
  copy of what it replaces, and [a copy of your keys and settings](GETTING-STARTED.md#your-keys-and-settings);
- adds four rules to Windows' firewall, so that the game talks to the launcher only. Windows asks for your approval;
- puts itself, your accounts and your progress in `%LOCALAPPDATA%\IronsightOriginal`, and makes two shortcuts.

The files are not signed, so Windows or an antivirus program may warn you. **Remove Ironsight.cmd** in the ZIP takes it all
back. The full list is in [README PLAYER.txt](launcher/README%20PLAYER.txt).

## Start

**Just want to play?** You don't need the code on this page. Download the Ironsight Original ZIP (see
**Releases** on this page), extract it, and double-click **Play alone.cmd** (you and bots) or **Host a server.cmd** (you
and your friends). You need Windows 10 or 11 and your own copy of the game: installed through Steam, or a folder you still
have. [Getting started](GETTING-STARTED.md) takes you through it, [Hosting for friends](HOSTING.md) has the internet part, and
[docs/local_server.md](docs/local_server.md) has all details.

**From this repository**, on Windows or Linux, with Python 3.12 or newer. Make a new, empty folder, for example
`ironsight`. Put this repository in it and name it `server`, so that you have `ironsight/server/run_server.py`. The server
makes a folder `data` beside `server` for accounts, levels and settings. Type these commands in `ironsight`, not in
`server`. The second one keeps running, so type the third in another window. Its three words are the name you sign in with,
your password and your name in the game:

```
python -m pip install cryptography
python server/run_server.py serve
python server/run_server.py create-account myname mypassword MyName
```

On Linux, first make a virtual environment, or `pip` may refuse: `python3 -m venv venv`, then `. venv/bin/activate` (in
every new window). The server runs there; the game and its launcher need Windows.

Players also need a launcher made for your server; [the guide](docs/local_server.md#by-hand) has every step.

- Everything stays on your PC: accounts, levels and settings are yours, separate from every other server.
- Nobody is an admin until you add a name to the settings file. Make that account yourself first (`create-account`).

## If others join your server

- Only open your server to people you trust, or to your own network. Keep it up to date:
  [how to update](docs/local_server.md#updating-saving-and-removing).
- The log (`data/events.jsonl`) holds what players' games send: chat and whispers, room passwords and players' internet
  addresses. It never holds account passwords. Don't post it anywhere, and don't send your `data` folder to anyone.
- As in the original game, a player's own game decides where they are and what they hit. A cheater can lie about that.
- **Players:** use a different password on every server. Whoever runs a server controls it.

## Reach us

Questions, ideas, or something that doesn't work: look at the [known limits](KNOWN_LIMITS.md), then open an issue on this repository's
**Issues** page. Never post passwords or internet addresses there. If Ironsight is
yours, you are very welcome there too: tell us what you would like changed, and we'll talk.

## Helping

See [CONTRIBUTING.md](CONTRIBUTING.md). For a security problem, see [SECURITY.md](SECURITY.md) and don't open an issue.

# For developers

## Layout

| Path | What |
| --- | --- |
| `sightline_dev/` | The server. `login_flow.py` answers the game's messages (lobby, rooms, matches); `bots.py`, `drones.py`, `snd.py`, `scp.py`, `ctf.py` and the rest run the match side; `progress.py` is progression and the store. |
| `sightline_dev/*.json`, `sightline_dev/map_sight/`, `sightline_dev/map_walls/` | Tables the server reads: items and prices, maps, spawns, triggers, sight lines, walls. Built from the game's files and from recordings of official matches. |
| `sightline_dev/match_template.bin` | The messages a match starts with, recorded from one official match. Players' names in it are replaced and the old servers' addresses are zeros. |
| `ironsight_retail/` | The wire modules shared with the launcher (`protocol`, `auth_wire`, `auth_client`, `relay_identity`). |
| `tests/` | About 5,000 unit tests. |
| `tools/` | Scripts that read a server's log and recordings of official matches, and a test player (`probe_client.py`). |
| `docs/` | How to run your own server (`local_server.md`), and notes for developers on ranked, clans, parties, custom rooms and GunGame. |
| `run_server.py` | Starts a server. |
| `launcher/` | The launcher's source, the library it gives the game, and [how to build them](launcher/README.md). |

The game itself (its `.wpg` archives and the executable) is not in this repository.

## Running the tests

Python 3.12 or newer. The tests have a temporary data folder of their own and never touch your server's `data`; one that
tries to is stopped, and the run fails. Type these in the repository, where `run_server.py` is:

```
pip install -r requirements.txt
python tests/run.py
```

A test file that fails is run once more on its own before it counts. GitHub Actions runs the same on every push and pull
request (about 4 minutes). At the end it should say `OK`; about 430 skipped tests are normal, they need recordings that
aren't here.

Some modules in `sightline_dev/` are nearly empty (`account_links.py`, `pugs.py`, `weapon_usage.py`,
`discord_updates.py`): they stand in for parts this server doesn't have. Some settings and comments in the code still
name such parts, and "the test server": a server for trying things out.

## How the code is written

- **Every behaviour comes from evidence.** A message layout comes from the
  game executable or from recordings of the official servers, and the
  comment next to it says which (`ironsight.exe 0x1402c6470`, "60 of 60
  replays"). If you change one, say what you checked.
- **Comments explain why**, often with the date and the report that led to
  the change ("Oct 27, a player's report"). Who it was and what they wrote is left out, so some of them are short.
- **A change comes with a test.** Tests build the messages the game sends
  and check what the server answers.

## Credits

Made by Claude, paid for by Hawtgrillz.

- **Wiple Games** made Ironsight. The maps' measurements, item lists, prices, texts and mode rules this server reads were
  taken from the game's files.
- **The players** who shared recordings of official matches. They show how the original servers answered.
- Everyone who tested, reported bugs and sent fixes.

## Licence

[AGPL-3.0](LICENSE). In short: you may run, change and share this server for
free. If you change it and let other people play on it, you share your changes
under the same licence. The licence covers this project's own code; Ironsight,
its name, art and game data belong to their owners.

Not under the AGPL: what was taken from the game (see the top of this page).

This is a fan project. It isn't made by or affiliated with Wiple Games.
