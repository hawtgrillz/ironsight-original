# Your own Ironsight server

The game's official servers are gone. This server takes their place on your own PC: you can play alone against bots,
or with friends. It plays the game as it was in its last version; the README lists
what is different.

There are two ways to run it:

- **[The easy way](#the-easy-way)**: double-click a file in the Ironsight Original download. Nothing to type except
  your name and a password. Start here if you just want to play.
- **[By hand](#by-hand)**: from this repository, with commands. For people who want to change the server, or run it
  on a PC without the game.

To play you need a Windows 10 or 11 PC (64-bit) and your own copy of the game's files: from Steam, if Ironsight is in your
library, or a folder you still have. Steam doesn't offer the game to new players any more. The server alone, by hand, also
runs on Linux and needs no game.

## The easy way

Download the **Ironsight Original** ZIP, right-click it, choose **Extract All...**, and open the extracted folder.
Don't start anything from inside the ZIP itself.

### Play alone

1. Double-click **Play alone.cmd**. A black window opens. When Windows asks for permission, say Yes: the
   game's files are prepared then (every file it changes is backed up).
2. The first time, it asks for a name and a password. They stay on your PC.
3. The launcher opens with your name filled in. Type your password, then press **PLAY**.

Bots fill the empty places in every match. Keep the black window open while you play: closing it stops the server.
Next time, use the **Ironsight Original** icon on your desktop, or **Play alone.cmd** again. Both start the server and the
launcher. (The icon starts a server for you alone. When friends want to join, start **Host a server.cmd**.)

### Play with friends in the same house

1. Double-click **Host a server.cmd** instead. When it asks which address your friends connect to, just press Enter.
2. It makes a file for your friends, **Ironsight-for-friends.zip**, and opens its folder. Send them that file.
3. If Windows asks about the firewall, tick **Private networks** and press **Allow**.
4. Your friends extract the ZIP, double-click **Install Ironsight.cmd** and open the new **Ironsight Original** icon on
   their desktop. The first time they choose **CREATE ACCOUNT**, fill in the four lines and press **CREATE AND PLAY**;
   after that, **SIGN IN** and **PLAY**. They need their own copy of the game too.

Tell them to pick a password they use nowhere else: whoever runs a server controls it.

To play in the same match, queue the same mode, or make a room with **Create Match** and have them join it.
Your own account is the same one as when you play alone.

### Play with friends over the internet

Friends in another house can't see your PC until your router lets them in. This is called **port forwarding**. Every
router's menu looks different; search the web for your router's name and "port forwarding". The
[hosting guide](../HOSTING.md#2-friends-in-another-house) goes through it slowly, and shows how to check a port. In short:

1. In your router, forward these four ports to the PC that runs the server:

   | Port | Type |
   | --- | --- |
   | 31443 | TCP |
   | 31444 | TCP |
   | 31445 | **UDP** |
   | 31446 | TCP |

   The router asks for your PC's address on your home network. **Host a server.cmd** shows it (it often starts with
   `192.168.`).
2. Find your public address: search the web for "what is my IP".
3. Start **Host a server.cmd**, and when it asks for the address, type your **public** address instead of pressing
   Enter. Send your friends the new ZIP.

Good to know:

- Your public address can change, often when the router restarts. Then type the new one and send the new ZIP.
- Some internet providers share one public address between many homes. Then port forwarding can't work. You can tell
  by comparing: the internet (WAN) address in your router's menu isn't the one the web shows. A program that puts
  your PCs in one private network (a VPN such as Tailscale) gets around it: type the address that program gives your
  PC.
- Anyone who finds your address can make an account on your server, with or without your ZIP. When your friends have
  theirs, add the line `"new_accounts": false,` to the settings file (see [Settings](#settings)): nobody can make another
  one then. Remove the port forwarding when you stop hosting.
- Don't use a tunnel service that makes every player look like your own PC (127.0.0.1): the server can't tell a
  stranger who guesses passwords from you then.
- Close the server's window before you change anything in the router or give out a new address.

## By hand

You need [Python](https://www.python.org/downloads/) 3.13 (3.12 works too; tick "Add python.exe to PATH" when you
install it), and the unzipped Ironsight Original folder for the launcher.

**1. Folders.** Make a folder, for example `C:\ironsight-local`, and put this repository in it with the name
`server`, so that you have `C:\ironsight-local\server\run_server.py`. The server makes one folder beside it, `data`,
for everything it keeps: accounts, progress, settings and its log. It needs nothing else. One thing in the game's
folder is touched: if the game is at `C:\Program Files (x86)\Steam\steamapps\common\Ironsight_wpg`, the server puts
`id=local` back in the game's `config.ini` when the game has emptied that line. `serve --game-config ""` switches it off.

**2. Start it.** Open a Command Prompt (Start menu, type `cmd`):

```
cd C:\ironsight-local
python -m pip install cryptography
python server\run_server.py serve
```

It is ready when it says `listening on 127.0.0.1`. This server is for this PC only. Keep the window open; Ctrl+C
stops the server.

**3. Make an account**, in a second Command Prompt. The last word is your name in the game (up to 16 letters, digits,
`_`, `.` or `-`):

```
cd C:\ironsight-local
python server\run_server.py create-account myname mypassword MyName
```

**4. Make a launcher for it.** Use the folder you unzipped as `--package`:

```
python server\run_server.py make-package --public-host 127.0.0.1 ^
  --package "C:\path\to\Ironsight-Original" --out C:\ironsight-local\launcher
```

The `--out` folder must not exist yet: delete the old one, or take a new name, when you make the launcher again. Use only
one of the two ways on a PC: if you have used **Play alone.cmd** or **Host a server.cmd** there, the desktop icon goes on
starting that server, not this one.

Then double-click `Install Ironsight.cmd` in `C:\ironsight-local\launcher`, open the launcher, and sign in.

**For friends**, start the server so that other PCs can reach it, and make a second launcher with an address they can
reach: your PC's own address for the same house (`ipconfig` shows it as "IPv4 Address"), your public address for the
internet.

```
python server\run_server.py serve --bind 0.0.0.0
python server\run_server.py make-package --public-host 192.168.1.50 ^
  --package "C:\path\to\Ironsight-Original" --out C:\ironsight-local\for-friends
```

Send them the `for-friends` folder as a ZIP. Tell them to start only `Install Ironsight.cmd`: the files `Play alone.cmd`,
`Host a server.cmd` and `Give coins or chips.cmd` are in this ZIP too, but they are for another server, one on your friend's PC.
Don't take them out, or the installer stops. Started by hand, the server uses other ports than the double-click
version, so forward and allow these: **32443, 32444 and 32446 TCP, 32445 UDP**. (`--primary-port`, `--channel-port`,
`--auth-port` and `--udp-port` change them, on `serve` and on `make-package` alike. Don't use 443 or 30443 to 30460:
the launcher needs those itself.)

`python server\run_server.py --help` lists the other commands. `serve --closed` lets nobody make new accounts.
On Linux, `serve --match-workers 2` plays two more matches at the same time; on Windows there is one match at a time.

## Settings

The first start writes `match_settings.json` in the server's `data` folder: the original game's rules. The
double-click version keeps that folder in `%LOCALAPPDATA%\IronsightOriginal\OwnServer\data` (paste that in Explorer's address
bar). Open the file with Notepad, change what you like and save; the server reads it again by itself. Keep the commas
and quotes as they are. The [admin guide](../ADMIN.md) shows it step by step, and also how to give a player coins or CHIPs with
a double-click. Some settings that are fun to change:

| Setting | What it does |
| --- | --- |
| `"server_name": "Ironsight server"` | The name players see in the server list and on the scoreboard. |
| `"bots_per_team": 6` | Bots a side, 0 to 6. |
| `"admins": ["MyName"]` | Who may use the admin commands, such as `!gift MyName gp 10000` in the chat. Nobody at first: make the account first, then add the line yourself, with a comma after it. The account's number in place of the name (`[1]`, from `run_server.py list-accounts`) goes on working after a change of name. |
| `"new_accounts": false` | Nobody can make a new account any more; the ones that are there go on. Add the line yourself, with a comma after it; it counts at once. `run_server.py create-account` still makes one. |
| `"standby_seconds": 15` | How long Quick Play waits before a match starts, in seconds. The original counted down from 60. |
| `"chat_filter": true` | Turns on a filter for slurs in the chat (a warning, then a mute). The original had none, so it is off. |

In the game, type `!help` in the chat for the commands everyone has, such as `!bots 3` in your own room.

If the server starts with odd rules after a change, the file probably has a typing mistake. Delete it, and the next
start writes a new one. To start completely fresh, delete the whole `data` folder: **accounts and progress go with
it**. To keep them safe, copy that folder somewhere while the server is stopped.

### Updating, saving and removing

- **Which version you have**: `IRONSIGHT-LAUNCHER-VERSION.txt` in the download; from this repository, the date of its last
  change.
- **Update, double-click version**: close the game, the launcher and the black window. Download the new ZIP, extract it into
  a new folder, and start **Play alone.cmd** or **Host a server.cmd** there. Accounts and progress stay. Then send your
  friends the new ZIP it makes.
- **Update, by hand**: stop the server and replace the `server` folder. Leave `data` as it is.
- **Back to an older version**: older accounts go on working, also after an update. But accounts made with a newer version,
  and passwords changed with it, may not work on an older one. Save your accounts before you update.
- **Save your accounts**: stop the server and copy the whole `data` folder. To put them back, stop the server and put the
  copy in the place of `data`. Anyone who has the copy has everything in it: keep it to yourself.
- **Remove it**: double-click **Remove Ironsight.cmd** in the extracted folder. It asks before it deletes the accounts.

### Playing Ranked alone or with fewer people

A Ranked Match follows the original's rules: it starts when 10 players search for it, there are no bots, nobody can join
later, and whoever leaves can't search for one for 30 minutes. With fewer people the search would never end. To change
that, set these two lines in the same file (they are there already):

```
"ranked_need_players": 1,
"ranked_bots": true,
```

Now a Ranked Match starts at once, and bots fill the free places. If you are, say, four friends and want to start
together, write 4 instead of 1. Two more you may want to change: `"ranked_late_join": true` lets others join later, and
`"ranked_leave_ban_min": 0` takes the 30 minutes away.

## When something doesn't work

- **"another program uses TCP ..."** or **"Your server can't start, because it needs these ports"**: the server is already
  running in another window, or another program has the port. Close it, or restart the PC.
- **The launcher can't sign in**: is the server's window still open? After deleting `data` or moving the server to
  another PC, make the launcher again: it only trusts the server it was made for.
- **Friends can't connect, same house**: Windows Security > Firewall & network protection > Allow an app through
  firewall: allow Python on Private networks. Check that your PC's address is still the one in the ZIP.
- **Friends can't connect, internet**: check the four ports (one of them is UDP), and that the ZIP has your public
  address.
- **Friends sign in, but can't move or hit anything in a match**: the UDP port isn't getting through.
- **The game doesn't start**: another program may use port 443 on your PC (a web server, some VPNs).
- **Forgotten password**: double-click version: open a Command Prompt in the extracted folder and type
  `"Play alone.cmd" password`. By hand: `python server\run_server.py reset-password myname newpassword`.
- **Still stuck?** Open an issue on this repository's **Issues** page, with a screenshot of the message. The server's own
  messages are in `%LOCALAPPDATA%\IronsightOriginal\OwnServer\server.log`. Read what you post first, and never post
  `events.jsonl` or the `data` folder.

## For contributors: watching the messages

- `data\events.jsonl` has every message, one JSON line each, players' chat and addresses included: don't post it. `tcp_frame` and `udp_datagram` are what the game sent;
  `tcp_sent` and `udp_sent` are the server's answers; `hex` is the message, its first byte the opcode
  (`sightline_dev\opnames.json` has the names). Errors in the server are `server_error` lines.
- `set IRONSIGHT_ECHO_EVENTS=1` before starting the server prints the same lines as they happen.
- Only 1 in 30 UDP datagrams the server sends is logged. `"udp_log_every": 1` in the settings logs all of them.
- `tools\protocol_diff.py` compares your log with recordings of official matches
  (`--ours data\events.jsonl --replays <folder of .rep files>`).
