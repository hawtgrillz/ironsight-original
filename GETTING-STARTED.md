# Getting started

From nothing to playing Ironsight on your own server, step by step. You don't need to know anything about servers.

> This is a fan project. It isn't made by, or connected with, Wiple Games. The game itself is **not** in the download: you need
> your own copy.

There are three guides:

- **This one** gets you playing: alone against bots, or with friends.
- **[Hosting for friends](HOSTING.md)** has everything about friends, also in another house, and what to check if they can't get in.
- **[The admin guide](ADMIN.md)** is for later: giving a player coins or CHIPs, and changing the rules.

## 1. What you need

- A PC with **Windows 10 or 11** (64-bit).
- **Your own copy of Ironsight** on that PC: from Steam, if it's in your library, or a folder you still have.
- About 10 minutes the first time.

## 2. Download and unpack

1. On this project's **Releases** page, download the **Ironsight Original** ZIP.
2. Find the ZIP in your Downloads folder. **Right-click** it, choose **Extract All...**, then **Extract**.
3. Open the new folder, and the folder **Ironsight-Original** inside it. You are in the right place when you see
   **Play alone** and **Host a server**. (Windows may show them as *Play alone.cmd* and *Host a server.cmd*.)

> Don't start anything from inside the ZIP itself. It only works from the extracted folder.

Windows may say "Windows protected your PC", because the files aren't signed. If you took the ZIP from this project's Releases
page, choose **More info**, then **Run anyway**.

## 3. Play alone, with bots

1. Double-click **Play alone**. A **black window** opens. That window *is* your server.
2. It looks for the game. If it can't find it, it asks: drag the folder that has *ironsight.exe* in it into the black window, and
   press Enter.
3. Windows asks once whether Windows PowerShell may make changes. Click **Yes**. The game's files are prepared then, and every
   file that changes is backed up.
4. The first time, the black window asks you for three things:
   - a **name**: 4 to 16 letters or numbers, no spaces. You sign in with it, and the others see it in the game;
   - a **password**: 8 letters or more. You don't see anything while you type. That's normal;
   - the same password again.
5. The **launcher** opens with your name in it. Type your password and press **PLAY**.
6. The game starts. If you never played Ironsight on this PC, it asks you to **Select a Control type** and offers you the Tutorial. If
   you did, it goes straight to the lobby, and [your keys stay as they are](#your-keys-and-settings).
7. After that you are in the lobby: press **PLAY** there and pick a mode. The match begins after about 15 seconds, and bots fill the
   empty places.

**Keep the black window open while you play.** Closing it stops your server.

Next time, double-click the new **Ironsight Original** icon on your desktop, or **Play alone** again. Both do the same.

> Don't start the game with Steam's Play button: it finds no server that way.

## 4. Play with friends in the same house

**You**, on the PC that is the server:

1. Double-click **Host a server** (not Play alone, and not the desktop icon: those are for you alone).
2. It asks which address your friends connect to. Press **Enter**.
3. It makes a file, **Ironsight-for-friends.zip**, and shows it to you in its folder. Send that file to your friends.
4. If Windows asks about the firewall, tick **Private networks** and click **Allow**.
5. Sign in and play as always. Keep the black window open.

**Your friends**, each on their own PC, with their own copy of the game:

1. Right-click the ZIP you sent, **Extract All...**, and open the new folder.
2. Double-click **Install Ironsight**. It first asks whether they trust you: whoever makes such a ZIP could put anything in it.
3. Open the new **Ironsight Original** icon on the desktop.
4. The first time, choose **CREATE ACCOUNT**, fill in the four lines, and press **CREATE AND PLAY**. After that, **SIGN IN**.

**To get into the same match:** pick the same mode at the same time. Or one of you makes a room with **Create Match**, and the others
join it.

Friends in another house can play too, but your router has to let them in: [Hosting for friends](HOSTING.md#2-friends-in-another-house) shows
it step by step.

## 5. Stop, and start again

- **Stop:** close the game, then the black window.
- **Start again:** the desktop icon or **Play alone** (for you), **Host a server** (with friends). Accounts and progress are kept.

## 6. When it doesn't work

| What you see | What to do |
| --- | --- |
| "Some files are missing next to this one" | You started it inside the ZIP. Extract the ZIP first (step 2). |
| "Ironsight was not found" | Drag the folder that has *ironsight.exe* in it into the black window and press Enter. |
| "its ironsight.exe is not the version this launcher is made for" | In Steam: right-click Ironsight, Properties, Installed Files, Verify. Then try again. |
| You clicked No when Windows asked | Nothing was changed. Start the same file again and click Yes. |
| "Your server can't start, because it needs these ports" | The server already runs in another window: look on the taskbar. Otherwise close the program it names, or restart the PC. |
| The launcher can't sign in | Is the black window still open? |
| A friend can't connect | [Check whether a port is open](HOSTING.md#check-whether-a-port-is-open), and the rest of that page |
| You forgot your password | [Forgotten password](ADMIN.md#forgotten-password) |

The full list: [When something doesn't work](docs/local_server.md#when-something-doesnt-work).

## Your keys and settings

The game keeps your keys, mouse, picture and sound in one file, for every launcher on this PC. Before this launcher changes anything, it
saves a copy of it. The black window shows where, and the copy stays when you remove the launcher.

A new player is asked once to **Select a Control type**, and the game then sets all keys to standard. So the launcher looks first: if the
file has keys in it, the server doesn't ask, and doesn't offer the Tutorial either, because the two belong together. Keys that you change
in the game are changed for every launcher.

If you ever want your settings from before back:

1. Close the game.
2. Open the game's folder, and the folder **ini** in it. You see **ironsight_local** and, with a date, **My settings ... before Ironsight
   Original**. (Windows may show *.ini* behind the names.)
3. Rename **ironsight_local** to **old**.
4. Right-click **My settings ...**, choose **Copy**, then **Paste** in the same folder. Rename the new copy to **ironsight_local**. If the other
   names end in *.ini*, this one has to as well.
5. Start the game with the launcher as always.

## Next

- [Give a player coins or CHIPs](ADMIN.md#give-a-player-coins-or-chips)
- [Change the rules](ADMIN.md#change-the-rules)
