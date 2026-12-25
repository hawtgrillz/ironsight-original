# SPDX-License-Identifier: AGPL-3.0-only
"""One Metal Reaper, not two (Oct 27). The owner's game built a second copy of a drone it flies when
its b1 03 came with the d1 (~25 ms after the a1; official 66-111 ms, one d1
each): a second Orca, which dropped a second walker. The owner's b1 03 now
comes later, and a second drop for the same slot is no new call."""
from pathlib import Path
import struct
import sys
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import drones, login_flow, matchstate  # noqa: E402
from tests.test_drones import MetalReaper  # noqa: E402


class SecondDrop(MetalReaper):
    def test_a_second_drop_right_after_is_ignored(self):
        self.called(now=5007.1)
        again = self.A1[:2] + bytes.fromhex("426a65410010e24500002e44") + self.A1[14:]
        self.assertEqual(drones.direct_call(0x7D2, again, 0, now=5007.2, player_id=self.PID), ([], []))
        self.assertEqual(drones.direct_call(0x7D2, again, 0, now=5012.0, player_id=self.PID), ([], []))


class FakeSession:
    def __init__(self, launch_id, account_id):
        self.launch_id = launch_id
        self.account_id = account_id
        self.pushed = []
        self.push = self.pushed.append


class OwnerGetsItLater(unittest.TestCase):
    def setUp(self):
        saved = dict(matchstate.MATCH.players)
        matchstate.MATCH.players.clear()
        self.addCleanup(lambda: (matchstate.MATCH.players.clear(), matchstate.MATCH.players.update(saved)))
        self.owner_s, self.other_s = FakeSession(b"O" * 16, 61), FakeSession(b"T" * 16, 62)
        self.owner = matchstate.Player(self.owner_s.launch_id, 61, "o", 0x7D2, 0, self.owner_s)
        self.other = matchstate.Player(self.other_s.launch_id, 62, "t", 0x7E2, 1, self.other_s)
        # other tests use the same launch ids: an entry time or UDP time one left behind made the background
        # thread's _reap_silent take "t" out as never heard (RemovePlayer b0 3e to the owner; Dec 17, full run)
        for lid in (self.owner_s.launch_id, self.other_s.launch_id):
            login_flow._entered_at.pop(lid, None)
            login_flow._udp_seen.pop(lid, None)
            login_flow._udp_never_out.discard(lid)
        matchstate.MATCH.players[self.owner_s.launch_id] = self.owner
        matchstate.MATCH.players[self.other_s.launch_id] = self.other

    def test_delayed_for_the_owner_at_once_for_the_others(self):
        b1 = [b"\xb1\x03" + bytes(60)]
        login_flow._owner_field_object_later(self.owner, b1)
        self.assertEqual(self.owner_s.pushed, [])
        deadline = time.monotonic() + 2.0
        while not self.owner_s.pushed and time.monotonic() < deadline:
            time.sleep(0.02)
        self.assertEqual(self.owner_s.pushed, b1)

    def test_not_after_leaving(self):
        login_flow._owner_field_object_later(self.owner, [b"\xb1\x03" + bytes(60)])
        matchstate.MATCH.players.pop(self.owner_s.launch_id)
        time.sleep(0.3)
        self.assertEqual(self.owner_s.pushed, [])

    def test_setting_zero_sends_at_once(self):
        saved = login_flow.match_settings
        login_flow.match_settings = lambda: dict(saved(), owner_b1_delay_ms=0)
        self.addCleanup(setattr, login_flow, "match_settings", saved)
        login_flow._owner_field_object_later(self.owner, [b"\xb1\x03"])
        self.assertEqual(self.owner_s.pushed, [b"\xb1\x03"])


class OwnerB1WithTheA1(MetalReaper):
    """Nov 4 (m55 "owner_b1_with_a1"): the carrier's b1 03
    goes to its owner right behind the a1, where the official one put it
    (01.rep: the call's z, 297.9 m towards -x, 70.8 m up, yaw 0xbfff), and
    the d1 doesn't send the owner a second one."""

    def test_early_b1_once(self):
        obj = self.carrier()
        a2 = b"\xa2" + struct.pack("<I", obj) + self.A2_BODY
        self.assertEqual(drones.owner_b1_early(0x7D2, a2, set()), [])          # trial off
        out = drones.owner_b1_early(0x7D2, a2, {23})
        self.assertEqual(len(out), 1)
        b1 = out[0]
        self.assertEqual(b1[:4], b"\xb1\x03\x17\x00")
        self.assertEqual(struct.unpack_from("<I", b1, 14)[0], obj)
        x, y, z = struct.unpack_from("<3f", self.A2_BODY, 0)
        self.assertEqual(struct.unpack_from("<3h", b1, 18), (int(x - 29600), int(y + 7000), int(z)))
        self.assertEqual(struct.unpack_from("<3H", b1, 24), (0, 0xBFFF, 0))
        self.assertEqual(struct.unpack_from("<I", b1, 36)[0], 0x7D2)           # the owner
        self.assertTrue(drones.owner_had_b1_early(b"\xd1" + struct.pack("<I", obj)))
        self.assertEqual(drones.owner_b1_early(0x7D2, a2, {23}), [])           # only once
        self.assertEqual(drones.owner_b1_early(0x7D3, a2, {23}), [])           # not someone else's

    def test_not_for_other_drones(self):
        to_all, mine = drones.reserve(0x7D2, 2, 0, now=5000.0)
        obj = struct.unpack_from("<I", mine[0], 6)[0]
        self.assertEqual(drones.owner_b1_early(0x7D2, b"\xa2" + struct.pack("<I", obj) + self.A2_BODY, {14}), [])


class ObserverB1WithTheA1(unittest.TestCase):
    """The Observer's start, from official 20.rep: the
    a2's x, y + 155, z, its yaw (pitch and roll 0), as its d1 and b1 03."""
    A2 = bytes.fromhex("a215060000a316da444130f8417c4750c53b3f2ec13cff31430000000062cdfbbcfba145be46107bbf00")

    def setUp(self):
        drones.reset()
        self.addCleanup(drones.reset)

    def test_observer_start(self):
        obj = 0x0615
        drones._OBJ[obj] = {"owner": 0x7D2, "slot": 0, "drone": 7, "item": 0x15A5, "uid": 0x0DA9E1C6,
                            "called": True, "dir": bytes(6)}
        out = drones.owner_b1_early(0x7D2, self.A2, {7})
        self.assertEqual(len(out), 1)
        self.assertEqual(struct.unpack_from("<3h", out[0], 18), (1744, 186, -3332))     # official b1 03
        pitch, yaw, roll = struct.unpack_from("<3H", out[0], 24)
        self.assertEqual((pitch, roll), (0, 0))
        self.assertAlmostEqual(yaw, 32402, delta=1)          # official 32402 (its d1's own float)
        self.assertEqual(drones.owner_b1_early(0x7D2, self.A2, {7}), [])

    def test_facing_past_180_degrees(self):
        # the test server, Nov 5: "'H' format requires 0 <= number
        # <= 65535" for a call whose yaw read negative, after the drone was
        # marked, so its owner got no b1 03 at all
        obj = 0x0615
        drones._OBJ[obj] = {"owner": 0x7D2, "slot": 0, "drone": 7, "item": 0x15A5, "uid": 0x0DA9E1C6,
                            "called": True, "dir": bytes(6)}
        a2 = bytearray(self.A2)
        struct.pack_into("<f", a2, 21, 250.0)                # rotation y: 250 degrees
        out = drones.owner_b1_early(0x7D2, bytes(a2), {7})
        self.assertEqual(len(out), 1)
        self.assertEqual(struct.unpack_from("<H", out[0], 26)[0], int(250.0 * 65536 / 360) & 0xFFFF)
        self.assertTrue(drones._OBJ[obj]["owner_b1_early"])


if __name__ == "__main__":
    unittest.main()
