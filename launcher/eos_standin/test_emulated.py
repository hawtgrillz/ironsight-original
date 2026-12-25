#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-only
# Copyright (C) 2026 the contributors of this project, AGPL-3.0-only
"""Runs the finished DLL together with pieces of the real game, without Windows.

    PYTHONPATH=../tools python3 test_emulated.py ../game/ironsight.exe

Needs the Python packages pefile and unicorn (a processor emulator). The DLL and
the game's program are placed in an emulated memory, the game's import table is
connected to the DLL, and then the game's own functions for start, Steam step,
frame, anti-cheat request and end are run. Windows, Steam and the parts of the
game around these functions are replaced by small stand-ins in this script, so
this does not replace a test on a PC.
"""
import os
import struct
import sys

import pefile
from unicorn import Uc, UcError, UC_ARCH_X86, UC_HOOK_CODE, UC_MODE_64
from unicorn.x86_const import *

HERE = os.path.dirname(os.path.abspath(__file__))
STUBS, HEAP, STACK, TEB, STOP = 0x10000000, 0x20000000, 0x30000000, 0x40000000, 0x50000000
failures = 0


def check(good, text):
    global failures
    print(("OK    " if good else "FAIL  ") + text)
    failures += not good


class Machine:
    def __init__(self, game_path, log_path=None, log_opens=True):
        self.uc = uc = Uc(UC_ARCH_X86, UC_MODE_64)
        for base, size in ((STUBS, 0x10000), (HEAP, 0x1000000), (STACK, 0x200000), (TEB, 0x10000), (STOP, 0x1000)):
            uc.mem_map(base, size)
        self.next = HEAP + 0x1000
        self.stubs, self.stub_count = {}, 0
        self.log_path, self.log_opens = log_path, log_opens
        self.log, self.game_says, self.boxes, self.packets = b"", [], [], []
        self.observer = None
        self.exports = {}
        self.dll = self.load(os.path.join(HERE, "EOSSDK-Win64-Shipping.dll"))
        self.game = self.load(game_path)
        # thread block: stack limit for the big-stack helper, thread variables
        uc.reg_write(UC_X86_REG_GS_BASE, TEB)
        self.w64(TEB + 0x58, TEB + 0x1000)
        self.w64(TEB + 0x1000, TEB + 0x2000)
        self.w64(TEB + 0x10, STACK)
        self.replace_game_parts()
        uc.hook_add(UC_HOOK_CODE, self.on_stub, begin=STUBS, end=STUBS + 0xFFFF)

    # --- memory
    def w64(self, a, v): self.uc.mem_write(a, struct.pack("<Q", v & (2**64 - 1)))
    def r64(self, a): return struct.unpack("<Q", self.uc.mem_read(a, 8))[0]
    def r32(self, a): return struct.unpack("<I", self.uc.mem_read(a, 4))[0]

    def new(self, data):
        """Memory with this content, or with that many zero bytes."""
        data = bytes(data)
        a, self.next = self.next, (self.next + len(data) + 0x3F) & ~0xF
        self.uc.mem_write(a, data)
        return a

    def text(self, a):
        out = b""
        while (c := bytes(self.uc.mem_read(a + len(out), 1))) != b"\0":
            out += c
        return out.decode("latin-1")

    def wide(self, a):
        out = b""
        while (c := bytes(self.uc.mem_read(a + len(out), 2))) != b"\0\0":
            out += c
        return out.decode("utf-16le")

    def string(self, a):
        """A std::string of the game."""
        return self.text(self.r64(a) if self.r64(a + 24) > 15 else a)

    # --- loading
    def load(self, path):
        pe = pefile.PE(path)
        base = pe.OPTIONAL_HEADER.ImageBase
        self.uc.mem_map(base, (pe.OPTIONAL_HEADER.SizeOfImage + 0xFFFF) & ~0xFFFF)
        self.uc.mem_write(base, pe.get_memory_mapped_image())
        for d in pe.DIRECTORY_ENTRY_IMPORT:
            for i in d.imports:
                name = (i.name or b"#").decode()
                if d.dll.lower().startswith(b"eossdk"):
                    self.w64(i.address, self.exports[name])
                else:
                    self.w64(i.address, self.stub(name))
        if path.lower().endswith(".dll"):
            self.exports = {s.name.decode(): base + s.address for s in pe.DIRECTORY_ENTRY_EXPORT.symbols}
        return base

    def stub(self, name, action=None):
        address = STUBS + 16 * self.stub_count
        self.stub_count += 1
        self.uc.mem_write(address, b"\xC3")     # "return"
        self.stubs[address] = action or getattr(self, "win_" + name, None) or (lambda m, *a: 0)
        return address

    def on_stub(self, uc, address, size, user):
        args = [uc.reg_read(r) for r in (UC_X86_REG_RCX, UC_X86_REG_RDX, UC_X86_REG_R8, UC_X86_REG_R9)]
        sp = uc.reg_read(UC_X86_REG_RSP)
        args += [self.r64(sp + 0x28 + 8 * i) for i in range(4)]
        uc.reg_write(UC_X86_REG_RAX, (self.stubs[address](self, *args) or 0) & (2**64 - 1))

    # --- running
    def call(self, function, *args):
        sp = STACK + 0x1F0000
        self.uc.mem_write(sp, bytes(0x100))
        self.w64(sp, STOP)
        for r, v in zip((UC_X86_REG_RCX, UC_X86_REG_RDX, UC_X86_REG_R8, UC_X86_REG_R9), args):
            self.uc.reg_write(r, v & (2**64 - 1))
        self.uc.reg_write(UC_X86_REG_RSP, sp)
        address = self.exports[function] if isinstance(function, str) else function
        self.uc.emu_start(address, STOP)
        return self.uc.reg_read(UC_X86_REG_RAX)

    def piece(self, start, end, **registers):
        """Runs the game's code from one address to another."""
        self.uc.reg_write(UC_X86_REG_RSP, STACK + 0x1E0000)
        for name, value in registers.items():
            self.uc.reg_write(globals()["UC_X86_REG_" + name.upper()], value)
        self.uc.emu_start(start, end)

    # --- Windows and Steam, as far as needed
    def win_GetEnvironmentVariableW(self, m, name, out, room, *_):
        if self.wide(name) != "IRONSIGHT_EOS_LOG" or not self.log_path:
            return 0
        self.uc.mem_write(out, (self.log_path + "\0").encode("utf-16le"))
        return len(self.log_path)

    def win_CreateFileW(self, m, path, *_):
        check(self.wide(path) == self.log_path, "      (only the file named by the variable is opened)")
        return 0x77 if self.log_opens else -1

    def win_WriteFile(self, m, handle, data, length, *_):
        self.log += bytes(self.uc.mem_read(data, length))
        return 1

    def win_InitOnceExecuteOnce(self, m, once, function, *_):
        if self.r64(once) == 0:
            self.w64(once, 2)
            # run the function by jumping to it; it returns to our caller
            self.uc.mem_write(STUBS + 0xFF00, b"\x90\xC3")
            sp = self.uc.reg_read(UC_X86_REG_RSP)
            self.w64(sp - 8, function)
            self.uc.reg_write(UC_X86_REG_RSP, sp - 8)
        return 1

    def win_GetModuleFileNameW(self, m, module, out, room, *_):
        name = "C:\\Games\\Ironsight\\ironsight.exe"
        self.uc.mem_write(out, (name + "\0").encode("utf-16le"))
        return len(name)

    def win_GetModuleHandleW(self, m, *_): return self.game
    def win_AddVectoredExceptionHandler(self, m, first, handler, *_): self.observer = handler; return 0x99

    def win_VirtualQuery(self, m, address, out, *_):
        for base, size in ((self.dll, 0x20000), (self.game, 0xF60000)):
            if base <= address < base + size:
                self.uc.mem_write(out, struct.pack("<QQIIQIIII", address & ~0xFFF, base, 0x80, 0, 0x1000, 0x1000, 0x20, 0x1000000, 0))
                return 48
        return 0

    def win_GetTempPathW(self, m, room, out, *_):
        self.uc.mem_write(out, "C:\\Temp\\\0".encode("utf-16le"))
        return 8

    def win_WideCharToMultiByte(self, m, page, flags, source, count, out, room, *_):
        data = self.wide(source).encode() + b"\0"
        if room & 0xFFFFFFFF:
            self.uc.mem_write(out, data)
        return len(data)

    def win_MessageBoxW(self, m, window, text, *_): self.boxes.append(self.wide(text)); return 1

    # --- parts of the game around the functions under test
    def replace_game_parts(self):
        def put(address, action):
            """Overwrites the start of a function with a jump to a stub."""
            self.uc.mem_write(address, b"\x48\xB8" + struct.pack("<Q", self.stub("", action)) + b"\xFF\xE0")

        self.manager = self.new(0x400)
        self.settings = self.new(0x3000)
        config = self.new(0x100)
        self.w64(config + 0x10, self.new(0x100))
        network = self.new(0x100)
        self.w64(self.manager + 0xB0, network)
        self.w64(network + 0x10, self.new(0x10))
        put(0x1403A8E10, lambda m, size, *_: m.new(size))                # memory
        put(0x1400B8000, lambda m, size, *_: m.new(size))
        put(0x14065EC00, lambda m, *_: 0)
        put(0x1400AE0C0, lambda m, *_: config)                           # settings
        put(0x1403ACDB0, lambda m, *_: 0)
        put(0x1402290C0, lambda m, *_: m.manager)                        # the game's main object
        put(0x1400ADF20, lambda m, *_: m.settings)
        for a in (0x14034CB00, 0x14034CB40, 0x14034CB80):                # the game's log
            put(a, lambda m, text, *_: m.game_says.append(m.wide(text)))
        put(0x1403AAEF0, lambda m, a, b, c, d, text, *_: m.game_says.append(m.wide(text)) or 2)
        put(0x1403AAE40, lambda m, a, b, c, d, text, *_: m.game_says.append(m.text(text)) or 2)
        put(0x1404A7AF0, lambda m, packet, *_: m.packets.append(b"") or packet)   # packets to the server
        put(0x1404A7B50, lambda m, *_: 0)

        def add(m, packet, data, count, *_):
            m.packets[-1] += bytes(m.uc.mem_read(data, count & 0xFFFF))
            return 1
        put(0x1404A83F0, add)
        # Steam's object: slot 0x70 gives out a ticket number
        table = self.new(0x200)
        for i in range(0, 0x200, 8):
            self.w64(table + i, self.stub("", (lambda m, *_: 7) if i == 0x70 else None))
        steam = self.new(struct.pack("<Q", self.new(struct.pack("<Q", table))))
        for d in pefile.PE(sys.argv[1]).DIRECTORY_ENTRY_IMPORT:
            for i in d.imports:
                if i.name == b"SteamInternal_ContextInit":
                    self.w64(i.address, self.stub("", lambda m, *_: steam))


def start_game(m):
    """The anti-cheat object of the game (0x38 bytes) and its sign-in object."""
    box, sign_in = m.new(0x38), m.new(0x60)
    m.w64(sign_in + 0x38 + 24, 15)          # an empty std::string
    m.w64(box + 0x20, sign_in)
    m.w64(m.manager + 0xE8, box)
    good = m.call(0x14012D730, box) & 0xFF
    m.piece(0x1402228FA, 0x140222918, rbx=box) if good else None
    return good, box, sign_in


TICKET = bytes(range(0x90, 0xC0))
FRAME = (0x140227711, 0x140227723)


def with_the_game(path):
    print("--- the game's own code with this library")
    m = Machine(path, log_path="C:\\Tëst\\eos.txt")
    good, box, sign_in = start_game(m)
    platform = m.r64(0x140D26B58)
    check(good == 1 and not m.boxes, "start: the game is content, no error message")
    check(platform and m.r64(sign_in + 8) and m.r64(sign_in + 16), "start: platform and sign-in interfaces stored")
    check(m.r64(box + 8) != 0 and m.uc.mem_read(box + 0x18, 1) == b"\x01", "start: anti-cheat interface stored, start complete")
    check(not [t for t in m.game_says if "Fail" in t or "Can't" in t], "start: no complaint in the game's log")

    m.piece(*FRAME)
    # Steam's answer: ticket number, 1 = fine, length, ticket
    answer = m.new(struct.pack("<IIi", 7, 1, len(TICKET)) + TICKET + bytes(64))
    m.call(0x14034C280, m.r64(m.call(0x14034C760) + 8), answer)
    check(m.string(sign_in + 0x38) == "", "Steam step: nothing arrives during the call")
    m.piece(*FRAME)
    user = m.string(sign_in + 0x38)
    check(user == "0" * 31 + "1", f"Steam step: with the next frame the game keeps the user id {user}")
    check(m.game_says[-1] == "ProductUserId saved %s", "Steam step: the game's log says so")
    said = len(m.game_says)
    m.piece(*FRAME)
    check(len(m.game_says) == said, "Steam step: the answer comes only once")

    m.packets.clear()
    m.call(0x1402E0FA0)
    check(m.uc.mem_read(box + 0x19, 1) == b"\0", "server message D5: no session begins")
    check(m.packets == [b"\x70\x03"], f"server message D5: the game sends only {[p.hex(' ') for p in m.packets]}, nothing from this library")
    print("        the game's log:", m.game_says[said:])
    m.piece(0x140223E51, 0x140223E8C, rdi=m.manager)
    check(b"EndSession" not in m.log, "end: no session, so nothing is ended")

    log = m.log.decode()
    check(TICKET.hex().upper() not in log.upper() and log.isascii(), "log: no ticket")
    # an error in the game's code and one in nowhere
    before = m.log
    for code, place in ((0xC0000005, 0x140001234), (0xC00000FD, m.dll + 0x1010), (0xC000001D, 0x1234), (0xE06D7363, 0x140001234)):
        record = m.new(struct.pack("<IIQQ", code, 0, 0, place))
        result = m.call(m.observer, m.new(struct.pack("<QQ", record, 0))) & 0xFFFFFFFF
        check(result == 0, f"crash line for {code:08X}: passes on")
    lines = m.log[len(before):].decode().split("\r\n")
    check(lines == ["crash#1 code=C0000005 at=ironsight.exe+1234", "crash#2 code=C00000FD at=EOSSDK-Win64-Shipping.dll+1010",
                    "crash#3 code=C000001D at=unknown+1234", ""], "crash lines have the agreed form")
    for _ in range(30):
        m.call(m.observer, m.new(struct.pack("<QQ", m.new(struct.pack("<IIQQ", 0xC0000005, 0, 0, 0x140001234)), 0)))
    check(m.log.count(b"crash#") == 20, "at most 20 crash lines")
    print("        " + m.log.decode().replace("\r\n", "\n        "))

    m = Machine(path)
    good, box, sign_in = start_game(m)
    m.call(0x1402E0FA0)
    check(good == 1 and m.uc.mem_read(box + 0x19, 1) == b"\0" and not m.log, "without Steam and without log: start and D5 go well, no file")

    # The opposite: the check above must be able to fail.
    m = Machine(path)
    m.uc.mem_write(m.exports["EOS_Platform_Create"], b"\x31\xC0\xC3")      # returns null
    check(start_game(m)[0] == 0, "counter-check: with a null platform the game does refuse")


def alone(path):
    print("--- the library alone")
    m = Machine(path, log_path="C:\\none\\eos.txt", log_opens=False)
    for name in m.exports:
        m.call(name, 0, 0, 0, 0)
    check(not m.log and m.observer is None, "null everywhere in all 36 functions, log folder missing: no crash, no file, no observer")

    for count in (0, 1, 1024):
        data = bytes((i * 7 + 0xAB) & 255 for i in range(count))
        source, out = m.new(data + b"\0"), m.new(b"#" * (2 * count + 8))
        size = m.new(struct.pack("<I", 2 * count + 1))
        r = m.call("EOS_ByteArray_ToString", source, count, out, size)
        good = r == 0 and m.text(out) == data.hex().upper() and m.r32(size) == 2 * count + 1 and m.uc.mem_read(out + 2 * count + 1, 1) == b"#"
        m.uc.mem_write(size, struct.pack("<I", 2 * count))
        m.uc.mem_write(out, b"#")
        good = good and m.call("EOS_ByteArray_ToString", source, count, out, size) != 0 and m.uc.mem_read(out, 1) == b"#"
        check(good, f"{count} bytes to text; one character less room is refused")

    calls = []
    note = m.stub("", lambda m, info, *_: calls.append((m.r32(info), m.r64(info + 8), m.r64(info + 16), m.r64(info + 24))))
    m.call("EOS_Connect_Login", 0, 0, 111, note)
    m.call("EOS_Connect_CreateUser", 0, 0, 222, note)
    check(not calls, "two requests: no answer during the calls")
    m.call("EOS_Platform_Tick", 1)
    check([c[1] for c in calls] == [111, 222] and all(c[0] == 0 and c[2] and c[3] == 0 for c in calls), "one tick: two answers, in order, own pointers")
    for i in range(70):
        m.call("EOS_Connect_Login", 0, 0, i, note)
    calls.clear()
    m.call("EOS_Platform_Tick", 1)
    check([c[1] for c in calls] == list(range(64)), "70 requests in one frame: the first 64 are answered (documented limit)")
    # A callback that asks again: machine code "sub rsp,28h; r9 = itself; call Login; add rsp,28h; ret"
    again = m.new(bytes(64))
    m.uc.mem_write(again, b"\x48\x83\xEC\x28\x49\xB9" + struct.pack("<Q", again) + b"\x48\xB8" + struct.pack("<Q", m.exports["EOS_Connect_Login"]) + b"\xFF\xD0\x48\x83\xC4\x28\xC3")
    m.uc.mem_protect(HEAP, 0x1000000, 7)
    m.call("EOS_Connect_Login", 0, 0, 0, again)
    count = [0]
    m.uc.hook_add(UC_HOOK_CODE, lambda *_: count.__setitem__(0, count[0] + 1), begin=again, end=again)
    for _ in range(5):
        m.call("EOS_Platform_Tick", 1)
    check(count[0] == 5, "a callback that asks again gets one answer per tick, no endless loop")

    m = Machine(path)
    steps = [0]
    m.uc.hook_add(UC_HOOK_CODE, lambda *_: steps.__setitem__(0, steps[0] + 1), begin=m.dll, end=m.dll + 0x20000)
    windows = [0]
    m.uc.hook_add(UC_HOOK_CODE, lambda *_: windows.__setitem__(0, windows[0] + 1), begin=STUBS, end=STUBS + 0xFFFF)
    m.call("EOS_Platform_Tick", 1)
    first, asked = steps[0], windows[0]
    m.call("EOS_Platform_Tick", 1)
    check(first > steps[0] - first > 0 and steps[0] - first < 60 and asked > 0 and windows[0] == asked,
          f"an ordinary tick is {steps[0] - first} processor instructions (the first {first}) and asks Windows for nothing")


try:
    with_the_game(sys.argv[1])
    alone(sys.argv[1])
except UcError as error:
    check(False, f"the emulated processor stopped: {error}")
    raise
print(f"\n{'SOMETHING FAILED' if failures else 'ALL OK'} ({failures} failed)")
sys.exit(1 if failures else 0)
