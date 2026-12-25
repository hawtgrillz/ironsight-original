# Known limits

What we know about already. You don't need to open an issue for these, but tell us if you know more about one.

**Hosting**

- **Playing from another home isn't tested by us yet.** It should work once the host has opened four ports in the router. If you try
  it, please tell us how it went. How to do it: [Hosting for friends](HOSTING.md).
- **On Windows, a server plays one match at a time.**
- **IPv4 only.** Some internet providers share one address between many homes. Hosting for other homes needs a detour then; the
  hosting page shows it.

**Playing**

- **A Ranked Match needs 10 real players**, as in the original game. It has no bots and waits until ten people search for one. The
  server's owner can change that with two lines: `"ranked_need_players"` and `"ranked_bots"`. The [admin guide](ADMIN.md#change-the-rules)
  shows where.
- **The Escort Drone in the Tutorial does no damage.** It was the same in the game's last version.
- **Space can press a button while you type in the chat.** If a button of the lobby is marked, the space bar presses it. This is
  the game's own bug.
- **Some items have no picture.** The game's own files have none for them.
- **Another launcher for Ironsight on the same PC:** all of them share the game's one settings file, so your keys are the same in both.
  After each change from one to the other, the game's files are prepared again. That takes a minute or two.
- **No Tutorial if you have played Ironsight on this PC before.** The game asks a new player to **Select a Control type** and then offers the
  Tutorial. Whatever is chosen there, the game writes over all keys, for every launcher on the PC. So the server doesn't ask somebody
  who has keys already. This launcher also keeps [a copy of your settings from before](GETTING-STARTED.md#your-keys-and-settings).

**Everything else** is on the [front page](README.md#what-is-different-from-the-original-game): what differs from the original game, and why.
