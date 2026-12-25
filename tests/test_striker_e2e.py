# SPDX-License-Identifier: AGPL-3.0-only
"""Striker through the match handler: what the other player gets."""
from pathlib import Path
import struct
import sys
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from ironsight_retail.protocol import Frame  # noqa: E402
from sightline_dev import login_flow, matchstate  # noqa: E402
from test_drones import FakeSession, REPLAY  # noqa: E402
from test_striker import A2, OFFICIAL_D1, _obj  # noqa: E402

drones = login_flow.drones


@unittest.skipUnless(REPLAY.exists(), "needs the recorded replay")
class StrikerFlow(unittest.TestCase):
    def setUp(self):
        login_flow.REPLAY_PATH = str(REPLAY)
        matchstate.MATCH.players.clear()
        login_flow.bots._PLAYERS.clear()
        login_flow.bots._STATE["finished"] = False
        drones.reset()
        self.handler = login_flow.make_login_handler(None)
        self.a = FakeSession(b"A" * 16, 1)
        self.b = FakeSession(b"B" * 16, 2)
        for s in (self.a, self.b):
            login_flow._match_mode[s.launch_id] = 1
            list(self.handler(s, Frame(0, bytes.fromhex("770000000000000000010000000000"))))
        self.pa = matchstate.MATCH.by_launch(self.a.launch_id)

    def tearDown(self):
        drones.reset()
        matchstate.MATCH.players.clear()
        login_flow.bots._PLAYERS.clear()
        login_flow.bots._STATE["bots"].clear()
        for s in (self.a, self.b):
            login_flow._match_mode.pop(s.launch_id, None)
            login_flow._round_clock.pop(s.launch_id, None)
            login_flow._lobby_sent.discard(s.launch_id)

    def test_three_planes_reach_the_others(self):
        st = drones._P[self.pa.entity]
        st["slots"][0] = {"drone": 6, "item": 0x159F, "uid": 0x0D014BF4}
        st["cycle"] -= 100000
        list(self.handler(self.a, Frame(0, b"\xd3\x00")))
        d3 = next(p for p in self.a.pushed if p[:1] == b"\xd3")
        obj = struct.unpack_from("<I", d3, 6)[0]
        self.a.pushed.clear(); self.b.pushed.clear()
        list(self.handler(self.a, Frame(0, _obj(A2, obj, 1))))
        planes = [obj]
        for i in range(3):
            a1s = [p for p in self.b.pushed if p[:1] == b"\xa1"]
            self.assertEqual(len(a1s), 1, i)
            self.assertEqual(len(a1s[0]), 63)
            self.assertEqual(a1s[0][43:55], A2[42 + 12 * i:54 + 12 * i])     # its point
            plane = struct.unpack_from("<I", a1s[0], 3)[0]
            if i:
                planes.append(plane)
            self.b.pushed.clear()
            list(self.handler(self.a, Frame(0, _obj(OFFICIAL_D1[i], plane, 1))))
            b1 = [p for p in self.b.pushed if p[:2] == b"\xb1\x03"]
            self.assertEqual(len(b1), 1)
            want = tuple(int(v) for v in struct.unpack_from("<3f", A2, 42 + 12 * i))
            self.assertEqual(struct.unpack_from("<3h", b1[0], 44), want)
            self.b.pushed.clear()
            login_flow._broadcast(drones.due_announcements(now=time.monotonic() + 0.41 * (i + 1)))
        self.assertEqual(len(set(planes)), 3)
        # plane 3's trigger and bomb go to the other player
        self.b.pushed.clear()
        trig = b"\xf0" + struct.pack("<I", planes[2]) + bytes.fromhex("010000000000000000")
        list(self.handler(self.a, Frame(0, trig)))
        self.assertIn(trig[:10], self.b.pushed)
        c96 = b"\x96" + struct.pack("<IH", planes[2], 9110) + bytes(52) + struct.pack("<I", 1500)
        list(self.handler(self.a, Frame(0, c96)))
        bomb = [p for p in self.b.pushed if p[:3] == b"\x9b\x96\x23"]
        self.assertEqual(len(bomb), 1)
        self.assertEqual(bomb[0][64:68], struct.pack("<I", planes[2]))


if __name__ == "__main__":
    unittest.main()
