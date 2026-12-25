#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 the contributors of this project, AGPL-3.0-only
"""Checks EOSSDK-Win64-Shipping.dll without running it.

    PYTHONPATH=../tools python3 check_static.py ../game/ironsight.exe

Needs the Python packages pefile and capstone. Compares the library with the
game's program: the names, what the library needs from Windows, the places in
the game's code on which our structure offsets rest, and what must not be in
the file. Exit code 0 if everything is right.
"""
import os
import re
import sys

import capstone
import pefile

HERE = os.path.dirname(os.path.abspath(__file__))
LIBRARY = "EOSSDK-Win64-Shipping.dll"
GAME_SHA = "bcb600328a1aac579913c9e1878efed2cf3c5add541aa9ddfa0ef696b5e23a1b"
failures = 0


def check(good, text):
    global failures
    print(("OK    " if good else "FAIL  ") + text)
    failures += not good


# Address in ironsight.exe -> instruction that must stand there. Each one shows
# a size or an offset the stand-in relies on, or an answer the game insists on.
EVIDENCE = [
    (0x14012D7A2, "test eax, eax", "EOS_Initialize: anything but 0 ends the start"),
    (0x14012D7B7, "test eax, eax", "EOS_Logging_SetCallback: the same"),
    (0x14034BF78, "test rax, rax", "EOS_Platform_Create: null ends the start"),
    (0x14022290B, "test rax, rax", "anti-cheat interface: null ends the start"),
    (0x14034BF29, "cmp qword ptr [rbp - 0x28], 0", "container starts as null ..."),
    (0x14034BF62, "test rcx, rcx", "... and null is not released"),
    (0x14034C2EF, "lea ebx, [rax*2 + 1]", "ByteArray_ToString: room is 2 x bytes + 1"),
    (0x14034C320, "mov dword ptr [rbp - 0x39], ebx", "ByteArray_ToString: size has 32 bits"),
    (0x14034A0F5, "mov ecx, dword ptr [rcx]", "sign-in answer: result at +0, 32 bits"),
    (0x14034A1D7, "mov r15, qword ptr [r15 + 8]", "sign-in answer: own pointer at +8"),
    (0x14034A10E, "mov rcx, qword ptr [r15 + 0x10]", "sign-in answer: user at +0x10"),
    (0x14034A383, "mov rbx, qword ptr [r15 + 0x18]", "sign-in answer: continuance at +0x18"),
    (0x14034A542, "mov r15, rcx", "create-user answer: same form"),
    (0x14034A55E, "mov rcx, qword ptr [r15 + 0x10]", "create-user answer: user at +0x10"),
    (0x14034A0FF, "mov dword ptr [rbp - 0x49], 0x21", "user id text: room for 33 characters"),
    (0x1402E11E7, "test rax, rax", "message handler number: 64 bits, 0 = no session"),
    (0x1402E120E, "test eax, eax", "BeginSession: anything but 0 = no session"),
]


def main():
    game = pefile.PE(sys.argv[1])
    path = os.path.join(HERE, LIBRARY)
    lib = pefile.PE(path)
    data = open(path, "rb").read()

    import hashlib
    check(hashlib.sha256(game.__data__).hexdigest() == GAME_SHA, "this is the game program the notes are about")

    # --- names
    wanted = {i.name.decode() for d in game.DIRECTORY_ENTRY_IMPORT if d.dll.decode().lower() == LIBRARY.lower() for i in d.imports}
    symbols = lib.DIRECTORY_ENTRY_EXPORT.symbols
    given = [s.name.decode() for s in symbols if s.name]
    check(len(wanted) == 36, f"the game imports {len(wanted)} functions, all by name")
    check(set(given) == wanted and len(given) == len(symbols) == 36, "the library exports exactly these, none more, none misspelled")
    for name in sorted(wanted ^ set(given)):
        print("        differs:", name)
    code = lib.sections[0]
    check(all(not s.forwarder and code.contains_rva(s.address) for s in symbols), "every export is code in this file")
    header = open(os.path.join(HERE, "eos_standin.h"), encoding="utf-8").read()
    listed = set(header.split("#define EOS_ALL_FUNCTIONS(X)")[1].split("#endif")[0].replace("X(", " ").replace(")", " ").replace("\\", " ").split())
    check(listed == wanted, "the list in eos_standin.h is the same")

    # --- form of the file
    check(lib.FILE_HEADER.Machine == 0x8664 and lib.FILE_HEADER.IMAGE_FILE_DLL, "64 bit DLL")
    needs = {d.dll.decode().upper(): [i.name.decode() for i in d.imports] for d in lib.DIRECTORY_ENTRY_IMPORT}
    check(set(needs) == {"KERNEL32.DLL"}, "needs only KERNEL32.dll: " + ", ".join(needs))
    unwanted = ("WriteProcessMemory", "VirtualProtect", "CreateThread", "CreateRemoteThread", "LoadLibrary", "GetProcAddress", "CreateProcess", "VirtualAlloc")
    check(not [n for names in needs.values() for n in names if n.startswith(unwanted)],
          "asks Windows for nothing that loads code, starts threads or programs, or changes code")
    check(not hasattr(lib, "DIRECTORY_ENTRY_DELAY_IMPORT") and not hasattr(lib, "DIRECTORY_ENTRY_TLS"), "no hidden imports, no early start code")
    check(all(not (s.IMAGE_SCN_MEM_WRITE and s.IMAGE_SCN_MEM_EXECUTE) for s in lib.sections) and max(s.get_entropy() for s in lib.sections) < 7,
          "not packed, no section both writable and executable")
    check(lib.OPTIONAL_HEADER.DllCharacteristics & 0x140 == 0x140, "address randomisation and no-execute are on")

    # --- places in the game
    md = capstone.Cs(capstone.CS_ARCH_X86, capstone.CS_MODE_64)
    base = game.OPTIONAL_HEADER.ImageBase
    for address, expected, meaning in EVIDENCE:
        ins = next(md.disasm(game.get_data(address - base, 16), address))
        found = f"{ins.mnemonic} {ins.op_str}".strip()
        check(found == expected, f"{address:X}: {meaning}" + ("" if found == expected else f" (found: {found})"))

    # --- details page and texts
    info = {}
    for block in lib.FileInfo[0]:
        for table in getattr(block, "StringTable", []):
            info.update({k.decode(): v.decode() for k, v in table.entries.items()})
    check(info.get("FileDescription") == "Ironsight offline EOS stand-in" and info.get("FileVersion") == "1.0", "version details: name and version")
    check(info.get("Comments") == "Ironsight stand-in for EOSSDK. Not made by Epic. No EasyAntiCheat.", "version details: what it is not")

    both = data + data.replace(b"\0", b"")      # the second part finds 16-bit text too
    low = both.lower()
    check(b"protected" not in low, "no claim to protect anything")
    count = low.count(b"easyanticheat")
    check(count and count == low.count(b"no easyanticheat"), '"EasyAntiCheat" only as "no EasyAntiCheat"')
    check(not [w for w in (b"http", b"www.", b".com", b"127.0.0.1", b"ws2_32", b"wininet") if w in low], "no network address, no network library")
    check(not re.search(rb"[A-Za-z]:\\[A-Za-z]", both) and b"/home/" not in both, "no folder names of the builder")
    # The keys which the game hands to EOS_Platform_Create, taken from the game itself.
    keys = [game.get_string_at_rva(rva).rstrip(b"\0") for rva in (0x9E0900, 0x9E09A0, 0x9E0978, 0x9E09F8, 0x9E09C8)]
    check(all(len(k) >= 32 for k in keys) and not [k for k in keys if k in data], "no key of the game's makers")

    print(f"\n{'SOMETHING FAILED' if failures else 'ALL OK'} ({failures} failed)")
    return 1 if failures else 0


sys.exit(main())
