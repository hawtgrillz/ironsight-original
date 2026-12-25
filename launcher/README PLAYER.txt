IRONSIGHT ORIGINAL (FAN PROJECT)
================================

WHAT THIS IS
  A launcher for Ironsight, a game whose servers were closed by the company
  that ran it. It connects the game on your PC to a server of your own or of a
  friend. The game itself is not in here, and neither is an account: you need
  Ironsight installed on this PC. You make the account in the launcher. This
  is made by players. The company that made the game has nothing to do with
  it.

  THE GAME RUNS WITHOUT EASYANTICHEAT HERE. Nothing here protects you from
  cheats. EasyAntiCheat in your other games is left alone; close those games
  before you start this one.

WHAT YOU NEED
  Windows 10 or 11 (64-bit), and your own copy of the game's files on this PC:
  from Steam, if Ironsight is in your library, or a folder you still have.
  Steam doesn't offer the game to new players any more.

INSTALL
  1. Right-click the ZIP and choose "Extract All". Don't start anything from
     inside the ZIP.
  2. In the new folder, double-click one of these:
     "Play alone.cmd"         You downloaded the ZIP yourself. It starts a
                              server on this PC, for you only.
     "Host a server.cmd"      The same, and your friends can join.
     "Install Ironsight.cmd"  A friend who hosts sent you the ZIP. The other two
                              aren't in it.
  3. If it can't find the game, show it the folder with ironsight.exe in it.
  4. Windows may ask for an administrator's approval. It is needed for two
     things: to change files in the game's folder, and to add four rules to
     Windows' firewall. The rules keep the game from talking to anyone on the
     internet: it talks to the launcher on this PC, and only the launcher talks
     to the server. If you answer No, nothing in the game is changed.
  5. Start the game with "Ironsight Original" on your desktop. Not with Steam's
     Play button: the game finds no server that way.

A ZIP FROM A FRIEND
  Only from someone you know and trust, and from that person directly. The
  program in it gets an administrator's rights on your PC. Whoever made the ZIP
  could have put anything in it, and nothing in it can check that for you.
  "Install Ironsight.cmd" asks you about this first and shows the server's
  address.

WINDOWS OR AN ANTIVIRUS PROGRAM MAY WARN YOU
  The files are not signed: a signature costs money every year. And few people
  have them. So Windows may say "Windows protected your PC". "More info" and
  then "Run anyway" starts it all the same. An antivirus program may stop the
  launcher's EOS library or the changed ironsight.exe, because a program that
  changes another program's files looks suspicious to it.

  Be sure first that you have the right file: take it only from this project's
  Releases page, and compare its SHA-256 with the one that stands there. To
  see it, open the folder with the ZIP, hold Shift, right-click an empty place
  and choose "Open PowerShell window here" (or "Open in Terminal"). Type
  Get-FileHash and a space, then the ZIP's name in quotes, and press Enter. A
  ZIP from a friend stands on no page. If you are in doubt, don't run it.

  Never switch your antivirus program off for this. If you trust the file, it
  is enough to allow two folders there: the launcher's
  (%LOCALAPPDATA%\IronsightOriginal) and the game's. Take them off that list
  again when you remove the launcher.

EVERYTHING THAT IS CHANGED
  In the game's folder:

  EOSSDK-Win64-Shipping.dll   replaced with the launcher's own; the game's is
                              kept as EOSSDK-Win64-Shipping.dll.orig
  ironsight.exe               changed; the game's own is kept as
                              ironsight.exe.retail
  config.ini, and in ini\     a few settings; the files as they were are kept
  ironsight.ini and           with .pre-ironsight-player at the end of the name
  ironsight_local.ini
  ini\My settings ...ini     new: a copy of your keys and settings from before.
                              It stays when you remove the launcher. To use it:
                              close the game, delete ironsight_local.ini and
                              give a copy of this file that name
  data\script.wpg             some tables, texts and screens (15); the
  data\ui.wpg                 game's own ones are kept beside them, in files
                              with .orig- in the name
  d3d9.dll                    one from an old launcher is deleted; any other is
                              only renamed, to a name with .unrecognized- in it

  Five more of the game's archives are written to only if another launcher for
  this game changed them before:

  data\sound_weapon.wpg       data\map_riverside.wpg
  data\weapon_option.wpg      data\map_apartment.wpg
  data\weapon_sw.wpg

  This launcher puts nothing of its own in them. It puts the game's own parts
  back, from the copies that the other launcher kept. In a game that nobody
  changed it leaves them alone.

  Outside it:

  Windows' firewall           four rules, in the group "Ironsight - First Launch
                              Containment"
                              If you host and press Allow when Windows asks
                              about Python, Windows adds a rule of its own.
  Desktop and Start menu      the shortcut "Ironsight Original"
  C:\ProgramData              for a moment, with an administrator's rights: a
                              folder whose name begins with Ironsight-. If the
                              PC went off just then, you can delete it
  %LOCALAPPDATA%\             the launcher itself and your sign-in. If this PC
  IronsightOriginal           was the server: also the server, with all its
                              accounts and progress

THE WAY BACK
  1. Close the game, the launcher and the server's black window.
  2. In the unpacked folder, double-click "Remove Ironsight.cmd". Windows asks
     for an administrator's approval once.
  3. It gives the game its own files back from the kept copies, and takes out
     the firewall rules and the shortcuts. Then it asks before it deletes the
     folder with the launcher, your sign-in and, if this PC was the server, all
     accounts. That can't be undone. To keep the
     accounts, first copy this folder somewhere else:
     %LOCALAPPDATA%\IronsightOriginal\OwnServer\data
  4. To see whether everything is the game's own again, let Steam check it:
     Properties, Installed Files, Verify. That also helps if a kept copy is
     missing.

  Two things stay, and do no harm: the game's language, if the launcher had to
  set it, and Windows' own rule for Python, if you pressed Allow. You can delete
  that rule in Windows Security, Firewall, Allow an app.
  You can delete the unpacked folder and the ZIP yourself.

  A d3d9.dll that was only renamed keeps its new name, because the launcher
  doesn't know whose it is: d3d9.dll.unrecognized-<time>.disabled. Some graphics
  add-ons use that name. If you want yours back, name it d3d9.dll again. One
  from an old launcher that was deleted doesn't come back, and nobody needs it.

  If another launcher for this game is on this PC too: the removal also gives
  back what that one changed. Its downloads stay in the game's data folder, so
  it doesn't have to load them again. The next time you start it, it prepares
  the game again, and so changes it again.

ALONE, OR WITH FRIENDS
  "Play alone.cmd" starts a server on this PC, for you only, and then the game.
  "Host a server.cmd" starts one that your friends can join. HOW TO JOIN.txt
  says what they do.

  In the ZIP you downloaded there are two guides: a double-click opens them in
  your browser. "Getting started.html" goes through all of it step by step.
  "Admin guide.html" is for the server's owner: rules, accounts, and how to give
  a player coins or CHIPs ("Give coins or chips.cmd").

A NEW VERSION
  Close the game, the launcher and the server's black window. Extract the new
  ZIP into a new folder and start the same file as before. Your accounts and
  progress stay. If you host, send your friends the new ZIP it makes.
  Going back to an older version is another matter: accounts made with this one
  can't sign in there.

LICENCES
  The launcher is free software under the GNU Affero General Public License,
  version 3: see LICENSE.txt. It comes with Python and some of its packages,
  which have licences of their own, in the folder "runtime".

HELP
  Read the message on the screen first: it says what to do. If that doesn't
  help, send a screenshot of it to whoever runs the server you play on.

  Is it your own server? Open an issue on the Issues page of this project,
  where you downloaded the ZIP. Say which version you have (it is in
  IRONSIGHT-LAUNCHER-VERSION.txt) and add the screenshot. The logs are in
  %LOCALAPPDATA%\IronsightOriginal: OwnServer\server.log for the server, and
  launcher-error.log in the folder whose name begins with AccountLaunch. Read
  what you post first. Never post the folder OwnServer\data.
