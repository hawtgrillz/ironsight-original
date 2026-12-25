# Ironsight offline EOS stand-in 1.0

Copyright (C) 2026 the contributors of this project, AGPL-3.0-only

Ironsight does not start without a library named `EOSSDK-Win64-Shipping.dll` (Epic Online
Services). The game's official servers are gone. This library takes the game's calls, answers
"ready" and does nothing else, so that the installed game can be played on a fan server.

- It is not made by Epic Games and contains nothing of Epic's library.
- **It is not an anti-cheat.** There is no EasyAntiCheat in it.
- It has no network code, no settings and no thread of its own, and changes nothing in the
  game. It needs only `KERNEL32.dll`.

## Log

The library itself writes none. This project's launcher switches the log on at every start of the game: it lies in
`%LOCALAPPDATA%\IronsightOriginal\RunEvidence`. If the environment variable `IRONSIGHT_EOS_LOG` holds the full path of a file,
the library adds lines to that file (UTF-8): one with its name and version, one for the first
call of each function, and one for at most 20 program errors:

    crash#1 code=C0000005 at=ironsight.exe+1234

The number behind `+` is the distance from the start of that module, in hexadecimal. The game
handles some errors itself, so such a line does not have to mean a crash. If two threads fail
at the same moment, only one gets a line. Tickets, names and keys are never written.

## Building and testing (Linux)

    pip install --target ../tools ziglang==0.17.1 pefile capstone unicorn
    ./build.sh
    PYTHONPATH=../tools python3 check_static.py  path/to/ironsight.exe
    PYTHONPATH=../tools python3 test_emulated.py path/to/ironsight.exe

(The two Python programs and the test program's source are in the project's repository, in `launcher/eos_standin`.)

`check_static.py` compares the finished file with the game's program. `test_emulated.py` runs
it together with pieces of the game's own code in a processor emulator. Neither replaces a run
on Windows: put `test_standin.exe` and the DLL together into an empty folder and start it in a
console window.

## Files

| File | |
|---|---|
| `eos_standin.c`, `eos_standin.h` | the library |
| `eos_standin.rc` | the "Details" page of the file |
| `test_standin.c` | test program for Windows |
| `WHAT_THE_GAME_CALLS.md` | what the game asks for, with addresses |
