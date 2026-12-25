# The launcher

The source of everything in the Ironsight Original ZIP that is this project's own, apart from the server (the rest of this
repository). Licence: [AGPL-3.0](../LICENSE).

| Path | What |
| --- | --- |
| `Install Ironsight.cmd`, `Play alone.cmd`, `Host a server.cmd`, `Give coins or chips.cmd`, `Remove Ironsight.cmd` | What people double-click. |
| `scripts/` | The launcher (Windows PowerShell 5.1): installing, preparing the game, the window, sign-in, starting the game, and taking all of it off the PC again. |
| `src/` | Python programs the scripts call: sign-in and connection (`ironsight_retail/`), the changes to the game's files (`wpg_patch.py`, `exe_patch.py`), your own server (`ironsight_host.py`). |
| `client/` | The launcher's name and options (`product.json`) and its server list. |
| `eos_standin/` | The library the game loads in place of Epic Online Services (C). |
| `pack.py` | Puts all of it into a working package. |

**There is no EasyAntiCheat in it.** The game runs here without it, and nothing here protects from cheats.

## Building it

The scripts and the Python programs need no building: they run as they are here. Only the library is compiled.

1. **Get the ZIP** from Releases and unzip it. It holds what isn't in this repository: Python for Windows, and changed copies
   of six of the game's tables, its English texts and eight of its screens.
2. **The library**, if you want to build it yourself. On Linux, with Python:

   ```
   cd launcher/eos_standin
   python3 -m pip install --target ../tools ziglang==0.17.1
   ./build.sh
   ```

   It writes `EOSSDK-Win64-Shipping.dll`. With this version of the compiler it is byte for byte the file in the ZIP.
   `eos_standin/README.md` says how to test it.
3. **Put it together:**

   ```
   python3 launcher/pack.py "path/to/Ironsight-Original" --dll launcher/eos_standin/EOSSDK-Win64-Shipping.dll
   ```

   This copies your changes into the unzipped folder and writes the hashes the launcher checks. If you changed the list of
   changes to the game's program (`PATCHES` in `src/exe_patch.py`), add `--exe` with the game's own `ironsight.exe`.
4. Start `Play alone.cmd` in that folder. (`Install Ironsight.cmd` is only for a ZIP that `Host a server.cmd` has made for a friend.)

If you give a changed launcher to others, the licence asks you to give them your changed source too.
