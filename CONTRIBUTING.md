# Contributing

Thanks for helping. A few things about how this repository works.

## How changes get in

This repository is made from a larger private one, where the code is tested on running servers. So:

- Base your branch on the latest `main` and keep pull requests small and
  focused: one fix or feature each.
- A pull request that is accepted is applied to that code first, tested
  there, and shows up here with the next update. It may be adapted on the
  way; the pull request says how.
- This server plays the game as its last version was. Fixes that bring it
  closer to that are welcome; new content isn't what it is for.

## What a pull request needs

- **Tests.** `python tests/run.py` passes (GitHub Actions
  checks it), and new behaviour has a test of its own.
- **Evidence.** If you change how the server answers the game, say what
  shows the game expects it: an address in `ironsight.exe`, a recording of
  an official match, a test in the game. A guess that seems to work in one
  match can break another mode or map.
- **No game files.** Don't add the game's archives, executable,
  recordings or assets. For a change to a table (`sightline_dev/*.json`),
  say where the new values come from.
- **No personal data.** No keys, passwords, server addresses, players'
  names, Discord ids or IP addresses, in code, tests, comments or commit
  messages.

## Licence of your contribution

This project is licensed under the AGPL-3.0 (see [LICENSE](LICENSE)). By
opening a pull request you confirm that the work is yours to give, that it is
licensed under the AGPL-3.0, and that the project owner may also use it, in
changed or unchanged form, on this project's own servers and under other
licence terms.

## Security

If you find a way to take over someone's account, get items or currency
you shouldn't, or crash the server or other players' games, don't open a
public issue or pull request: see [SECURITY.md](SECURITY.md).

## Ideas that need a decision

New features, balance changes and anything players will notice are decided
by the project owner. Open an issue to propose one before writing it.
