# SPDX-License-Identifier: AGPL-3.0-only
"""Movement states, the own-state echo, the match clock and GameModeInfo."""
from pathlib import Path
import struct
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import login_flow, matchstate  # noqa: E402


class U:
    def __init__(self, launch):
        self.launch_id, self.account_id = launch, 0


class Sess:
    def __init__(self):
        self.pushed = []
        self.push = self.pushed.append


def dgram(inner):
    return bytes(3) + b"K" * 8 + b"\x00" + struct.pack("<H", len(inner)) + inner + bytes(4)


ENT = 0x50B
BLOCK2 = bytes(range(25))
MOVE = b"\x84\x07\x02" + struct.pack("<I", ENT) + BLOCK2
# own character (0x22: blocks 0x02 + 0x20) followed by an object entry
MULTI = (b"\x84\x09\x22" + struct.pack("<I", ENT) + BLOCK2 + b"\xaa" * 12
         + b"\x10" + struct.pack("<I", 0x701) + b"\xbb" * 16)


def c7s(replies):
    return [r[14:-4] for r in replies if r[14] == 0xC7]


class Lane:
    def __init__(self):
        self.sent = []

    def push(self, launch_id, datagram):
        self.sent.append((launch_id, datagram))


class SplitStates(unittest.TestCase):
    def test_single(self):
        chars, objs = login_flow.split_states(MOVE)
        self.assertEqual(chars, [(ENT, b"\x02" + struct.pack("<I", ENT) + b"\x07" + BLOCK2)])
        self.assertEqual(objs, [])

    def test_multi(self):
        chars, objs = login_flow.split_states(MULTI)
        self.assertEqual(chars[0][1], b"\x22" + struct.pack("<I", ENT) + b"\x09" + BLOCK2 + b"\xaa" * 12)
        self.assertEqual(len(objs), 1)
        self.assertEqual(objs[0][:6], b"\x10" + struct.pack("<I", 0x701) + b"\x09")
        self.assertEqual(objs[0][6:22], b"\xbb" * 16)
        self.assertEqual(len(objs[0]), 26)

    def test_garbage(self):
        self.assertIsNone(login_flow.split_states(b"\x84\x01\x02\x00"))


class Echo(unittest.TestCase):
    def setUp(self):
        matchstate.MATCH.players.clear()
        for launch in (b"A" * 16, b"B" * 16):
            # other test files use these two launches as well: entered half a minute ago and nothing by UDP since, the
            # server took B out of the match in the middle of a test (udp_never_out), in every full run
            for table in (login_flow._entered_at, login_flow._udp_seen, login_flow._udp_warned, login_flow._round_clock):
                table.pop(launch, None)
            for table in (login_flow._udp_never_out, login_flow._finished):
                table.discard(launch)
        self.a, self.b = Sess(), Sess()
        matchstate.MATCH.join(b"A" * 16, 1, "a", self.a)
        matchstate.MATCH.join(b"B" * 16, 2, "b", self.b)
        self.pa = matchstate.MATCH.by_launch(b"A" * 16)
        self.ent = self.pa.entity
        self._ms = login_flow.match_settings
        login_flow.match_settings = lambda: {}
        self.lane = Lane()
        self._lane = getattr(login_flow.lanes, "ACTIVE_UDP_LANE", None)
        login_flow.lanes.ACTIVE_UDP_LANE = self.lane

    def tearDown(self):
        login_flow.match_settings = self._ms
        login_flow.lanes.ACTIVE_UDP_LANE = self._lane
        matchstate.MATCH.players.clear()

    def multi(self):
        return MULTI.replace(struct.pack("<I", ENT), struct.pack("<I", self.ent))

    def test_own_shot_back_only_when_asked(self):
        # WeaponFire F1: to the others always; back to the shooter only with
        # "echo_own_fire" (Nov 9: the end-of-match highlight) or
        # "echo_own_actions"
        f1 = b"\xf1" + struct.pack("<I", self.ent) + bytes(22)
        mine = lambda out: [r[14:-4] for r in out if r[14] == 0xF1]
        self.assertEqual(mine(login_flow.udp_handler(U(b"A" * 16), dgram(f1))), [])
        self.assertTrue(any(d[14] == 0xF1 for _l, d in self.lane.sent))
        login_flow.match_settings = lambda: {"echo_own_fire": True}
        self.assertEqual(mine(login_flow.udp_handler(U(b"A" * 16), dgram(f1))), [f1 + bytes(12)])

    def test_counters_in_order(self):
        login_flow._own_prev.pop(b"A" * 16, None)
        for _ in range(6):
            replies = login_flow.udp_handler(U(b"A" * 16), dgram(self.multi()))
            counters = [struct.unpack_from("<I", r, len(r) - 4)[0] for r in replies]
            self.assertEqual(counters, sorted(counters))

    def test_new_match_forgets_old_echo(self):
        login_flow._own_prev[b"A" * 16] = [b"\xc7stale"]
        login_flow._drop_player(self.pa)
        self.assertNotIn(b"A" * 16, login_flow._own_prev)

class Pingtime(unittest.TestCase):
    def setUp(self):
        # bots left by other tests would get Pingtimes of their own here
        saved = dict(login_flow.bots._STATE["bots"])
        login_flow.bots._STATE["bots"].clear()
        self.addCleanup(lambda: login_flow.bots._STATE["bots"].update(saved))
        matchstate.MATCH.players.clear()
        matchstate.MATCH.join(b"A" * 16, 1, "a", Sess())
        matchstate.MATCH.join(b"B" * 16, 2, "b", Sess())

    def tearDown(self):
        matchstate.MATCH.players.clear()

    def test_ms_clock_for_everyone(self):
        login_flow._last_ping.pop(b"A" * 16, None)
        out = login_flow.pingtime(matchstate.MATCH.by_launch(b"A" * 16))
        self.assertEqual(sorted(struct.unpack_from("<I", m, 1)[0] for m in out), [1, 2])
        t = struct.unpack_from("<I", out[0], 5)[0]
        self.assertLess(abs(t - login_flow.server_ms()), 50)
        self.assertEqual(login_flow.pingtime(matchstate.MATCH.by_launch(b"A" * 16)), [])   # once a second


class NoClockModeInfo(unittest.TestCase):
    """GameModeInfo D0 puts the player back on the spawn: never on a timer."""

    def test_tdm_sends_no_periodic_d0(self):
        import time
        from types import SimpleNamespace
        p = SimpleNamespace(launch_id=b"D" * 16, entity=0x4B1, account_id=9)
        login_flow._match_mode[p.launch_id] = 1
        login_flow._round_clock[p.launch_id] = time.monotonic() - 25.0
        login_flow._last_mode_info.pop(p.launch_id, None)
        ms = login_flow.match_settings
        login_flow.match_settings = lambda: {}
        try:
            out = login_flow.periodic_updates(p)
            self.assertFalse([m for m in out if m[:1] == b"\xd0"])
            login_flow.match_settings = lambda: {"periodic_mode_info": True}
            out = login_flow.periodic_updates(p)
            self.assertTrue([m for m in out if m[:1] == b"\xd0"])
        finally:
            login_flow.match_settings = ms
            login_flow._round_clock.pop(p.launch_id, None)
            login_flow._match_mode.pop(p.launch_id, None)


if __name__ == "__main__":
    unittest.main()


class BotStateClock(unittest.TestCase):
    """Mode "client": bot states carry the player's game clock; bare packets
    have none."""

    def setUp(self):
        self.saved = login_flow.match_settings
        login_flow.match_settings = lambda: {"bot_clock": "client"}

    def tearDown(self):
        login_flow.match_settings = self.saved

    def test_clock_from_block_then_extrapolated(self):
        launch = b"C" * 16
        login_flow._client_clock.pop(launch, None)
        b2 = bytearray(BLOCK2)
        struct.pack_into("<I", b2, 21, 4_600_000)
        own = [b"\x02" + struct.pack("<I", ENT) + b"\x01" + bytes(b2)]
        self.assertEqual(login_flow._state_clock(launch, own), struct.pack("<I", 4_600_000))
        # a bare packet (own entry flags 0 + the dropped weapon): no block, so
        # the last clock moved on, never the object's bytes
        t = struct.unpack("<I", login_flow._state_clock(launch, []))[0]
        self.assertGreaterEqual(t, 4_600_000)
        self.assertLess(t, 4_601_000)
        login_flow._client_clock.pop(launch, None)

    def test_bare_packet_does_not_stamp_bots_in_the_future(self):
        import time as _t
        launch = b"E" * 16
        login_flow._client_clock[launch] = (4_600_000, _t.monotonic())
        bare = (b"\x84\xf6\x00" + struct.pack("<I", ENT) + b"\x10" + struct.pack("<I", 0x74D)
                + bytes.fromhex("000000000000bbf13601e80cb8ffaefe") + bytes.fromhex("9b01f603"))
        chars, _objs = login_flow.split_states(bare[:-4]) or ([], [])
        own = [e for ent, e in chars if ent == ENT]
        t = struct.unpack("<I", login_flow._state_clock(launch, own))[0]
        self.assertLess(abs(t - 4_600_000), 1000)
        login_flow._client_clock.pop(launch, None)


class SmoothBotClockBarePacket(unittest.TestCase):
    """Mode "smooth" (default): a bare packet's object bytes never become the clock."""

    def test_bare_packet_keeps_the_smoothed_clock(self):
        launch = b"F" * 16
        login_flow._clock_ema.pop(launch, None)
        login_flow._clock_last.pop(launch, None)
        b2 = bytearray(BLOCK2)
        struct.pack_into("<I", b2, 21, 4_600_000)
        own = [b"\x02" + struct.pack("<I", ENT) + b"\x01" + bytes(b2)]
        first = struct.unpack("<I", login_flow._state_clock(launch, own))[0]
        bare = (b"\x84\xf6\x00" + struct.pack("<I", ENT) + b"\x10" + struct.pack("<I", 0x74D)
                + bytes.fromhex("000000000000bbf13601e80cb8ffaefe") + bytes.fromhex("9b01f603"))
        chars, _objs = login_flow.split_states(bare[:-4]) or ([], [])
        own2 = [e for ent, e in chars if ent == ENT]
        t = struct.unpack("<I", login_flow._state_clock(launch, own2))[0]
        self.assertLess(abs(t - first), 1000)
        self.assertGreater(t, first - 1)


class SyncConfig(unittest.TestCase):
    def test_lost_sync_off_by_default(self):
        ms = login_flow.match_settings
        login_flow.match_settings = lambda: {}
        try:
            out = login_flow.client_sync_config(bytes.fromhex("f90a760000000000fa4300409c46"))
        finally:
            login_flow.match_settings = ms
        self.assertEqual(out, bytes.fromhex("f90a76000000000000000000409c46")[:2] + struct.pack("<If", 0x76, 0.0) + bytes.fromhex("00409c46"))

    def test_official_values_on_request(self):
        ms = login_flow.match_settings
        login_flow.match_settings = lambda: {"lost_sync_ms": 500}
        try:
            out = login_flow.client_sync_config(bytes.fromhex("f90a760000000000fa4300409c46"))
        finally:
            login_flow.match_settings = ms
        self.assertEqual(out.hex(), "f90a760000000000fa4300409c46")


class Reclock(unittest.TestCase):
    """Forwarded states move into the recipient's clock (Oct 22)."""

    def test_offsets_cancel(self):
        from sightline_dev import login_flow as lf
        lf._clock_samples[b"S" * 16] = [5000 + i for i in range(30)]     # sender's clock 5 s ahead
        lf._clock_samples[b"R" * 16] = [-300 + i for i in range(30)]     # recipient's 0.3 s behind
        self.addCleanup(lf._clock_samples.pop, b"S" * 16, None)
        self.addCleanup(lf._clock_samples.pop, b"R" * 16, None)
        delta = lf._wrap32(lf._clock_offset(b"R" * 16) - lf._clock_offset(b"S" * 16))
        self.assertEqual(delta, -5300)
        entry = b"\x02" + struct.pack("<I", 0x401) + b"\x0a" + bytes(21) + struct.pack("<I", 100000)
        out = lf._reclock_entry(entry, delta)
        self.assertEqual(struct.unpack_from("<I", out, 27)[0], 100000 - 5300)
        self.assertEqual(out[:27], entry[:27])
