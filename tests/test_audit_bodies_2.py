# SPDX-License-Identifier: AGPL-3.0-only
"""Nothing a real game never sends goes on to the others: sizes of a0, floats in shells, throws, attaches and movement, and
hits on things the map doesn't have (Dec 24, a search through every message type)."""
import struct
import sys
import types
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sightline_dev import login_flow as lf, map_tables  # noqa: E402

NAN, INF = struct.pack("<f", float("nan")), struct.pack("<f", float("inf"))
E = struct.pack("<I", 0x401)


class Bodies(unittest.TestCase):
    def test_radio_and_emotes_in_their_two_sizes(self):
        for size in range(2, 70):
            self.assertEqual(size in lf.PLAYER_MSG_BYTES[0xA0], size in (15, 21))

    def test_the_other_places_with_floats(self):
        for op, size, places in ((0x96, 63, (43, 47, 51)), (0x9B, 65, (44, 48, 52)), (0xBB, 55, (9, 41)),
                                 (0x8F, 56, (32, 52)), (0xFA, 97, (49, 93))):
            for at in places:
                msg = bytes([op]) + bytes(at - 1) + NAN + bytes(size - at - 4)
                self.assertEqual(lf._clean_floats(msg), bytes([op]) + bytes(size - 1), (hex(op), at))
        syringe = b"\x9b\x01\x03\xeb\x00" + b"\xff" * 12
        self.assertIs(lf._clean_floats(syringe), syringe)

    def test_movement_blocks(self):
        good = struct.pack("<3f", 1.5, -2.0, 0.0)
        for flag in (0x20, 0x08):
            for bad in (NAN, INF):
                (_e, out), = lf.split_states(b"\x84\x01" + bytes([flag]) + E + good[:4] + bad + good[8:], 7)[0]
                self.assertEqual(out[6:], bytes(12))
            (_e, out), = lf.split_states(b"\x84\x01" + bytes([flag]) + E + good, 7)[0]
            self.assertEqual(out[6:], good)

    def test_only_what_the_map_has_can_be_hit(self):
        settings, out, log = {}, [], []
        me = types.SimpleNamespace(launch_id=b"A" * 16, account_id=1, entity=0x401, team=1, session=None)
        for p in (mock.patch.object(lf, "current_map", lambda: 1019), mock.patch.object(lf, "match_settings", lambda: settings),
                  mock.patch.object(lf, "_broadcast", out.extend), mock.patch.object(lf, "_msg_refused", lambda *a: log.append(a[2])),
                  mock.patch.object(lf.matchstate, "MATCH", lf.matchstate.Match(players={me.launch_id: me})),
                  mock.patch.dict(lf._STATIC, clear=True), mock.patch.object(lf, "_log_event", lambda *a, **k: None)):
            p.start()
            self.addCleanup(p.stop)

        def hit(key):
            out.clear()
            inner = b"\x9d" + E + key + struct.pack("<H", 1) + bytes(37)
            lf.udp_handler(me, b"\x01" + struct.pack("<H", 15 + len(inner)) + b"K" * 8 + b"\0" + struct.pack("<H", len(inner)) + inner + E)
            return [m[:9] for m in out if m[:1] == b"\x9d"]
        real, other = map_tables.object_key("snd_tar_a"), map_tables.object_key("dest999")
        self.assertEqual(hit(real), [b"\x9d" + real])
        self.assertEqual((hit(other), log), ([], ["not on this map"]))
        with mock.patch.object(lf, "current_map", lambda: 1012):                 # Riverside: no list, as before
            self.assertEqual(hit(other), [b"\x9d" + other])
        settings["player_msg_checks"] = False
        self.assertEqual(hit(other), [b"\x9d" + other])

    def test_a_room_s_settings_and_texts(self):
        real = [bytes.fromhex(h) for h in (
            "01010000a040007c9248007c924800000000000048430000c8420000803ff8b9db4900002041000000c8420000803f00000100000088130000"
            "00000000ffb80b000000000000000000000000000000000000000000000000",
            "01010000803f007c124900002041000000c8420000803f000001000000b80b000000000000ffb80b00000000000000000000000000000000000"
            "0000000000000")]
        self.assertEqual([len(b) for b in real], [88, 64])
        for block in real:
            self.assertEqual(lf._clean_room_block(block), block)
            self.assertEqual(lf._clean_room_block(block[:6] + NAN + block[10:]), block[:6] + bytes(4) + block[10:])
        for odd in (b"", b"\x01", bytes(43), bytes(47)):
            self.assertEqual(lf._clean_room_block(odd), odd)
        self.assertEqual(lf._one_line("gg\n[Server] hello\r\t\u2028\x85 José 안녕"), "gg[Server] hello José 안녕")


if __name__ == "__main__":
    unittest.main()
