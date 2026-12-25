# SPDX-License-Identifier: AGPL-3.0-only
"""Capture the Flag (Dec 18): each flag event ends as the official server's did, the ContributionPoint once
more and the actor's DronePacket d2 once per ContributionPoint (15 CTF recordings: take b5 cd ad 98 ad b4 d2 d2,
return b5 cd ad b1 ad 98 ad b4 d2 d2 d2, capture b1 3e cd ad ad 98 d2 d2). "ctf_event_drone_packets", default on."""
import struct
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import bots, ctf, drones, login_flow  # noqa: E402

NAF, EDEN = 0x4A1, 0x4B1
PIDS = {NAF: 0x0ABCE11, EDEN: 0x0ABCE12}


class P:
    def __init__(self, ent):
        self.entity = ent


class Tail(unittest.TestCase):
    def setUp(self):
        login_flow._ctf_lock.acquire()
        self.addCleanup(login_flow._ctf_lock.release)
        self.settings = {}
        p = mock.patch.object(login_flow, "match_settings", lambda: dict(self.settings))
        p.start()
        self.addCleanup(p.stop)
        saved_players = dict(bots._PLAYERS)
        self.addCleanup(lambda: (bots._PLAYERS.clear(), bots._PLAYERS.update(saved_players)))
        bots._PLAYERS.clear()
        bots._STATE["object"] = 1000
        ctf.start_match(1006)
        self.addCleanup(ctf.reset)
        hook = bots._STATE.get("capture_reward_hook")
        bots._STATE["capture_reward_hook"] = lambda ent, msg: None
        self.addCleanup(bots._STATE.__setitem__, "capture_reward_hook", hook)
        for ent, pid in PIDS.items():
            bots._PIDS[ent] = pid
            bots._STATS.pop(("pid", pid), None)
            self.addCleanup(bots._PIDS.pop, ent, None)
            self.addCleanup(bots._STATS.pop, ("pid", pid), None)
            drones.join(ent, [(1, 5501, 0), None, None])          # a Spy Drone (1,000 points)
            self.addCleanup(drones._P.pop, ent, None)
        bots._PLAYERS[NAF] = {"team": 0, "dead": False, "pos": list(ctf.S["flags"][1]["pos"])}
        bots._PLAYERS[EDEN] = {"team": 1, "dead": False, "pos": [0, 0, 0]}

    def take(self):
        return ctf.on_pickup(NAF, b"\xb3" + struct.pack("<I", ctf.S["flags"][1]["obj"]))

    def test_take(self):
        took = self.take()
        self.assertEqual([m[0] for m in took], [0xB5, 0xCD, 0xAD, 0x98, 0xAD, 0xB4, 0xD2, 0xD2])
        ads = [m for m in took if m[0] == 0xAD]
        self.assertEqual(ads[0], ads[1])                                     # the same ad again
        d2 = [m for m in took if m[0] == 0xD2]
        self.assertEqual(struct.unpack_from("<I", d2[0], 2)[0], PIDS[NAF])  # the taker's own
        self.assertEqual(d2[0], d2[1])

    def test_the_d2_says_a_drone_the_points_made_ready(self):
        drones._P[NAF].update(bonus=960, score0=0)                          # 40 short of the Spy Drone
        took = self.take()                                                   # +50
        d2 = [m for m in took if m[0] == 0xD2][0]
        self.assertEqual(d2[-3:], b"\x01\x00\x00")

    def test_capture(self):
        self.take()
        bots._PLAYERS[NAF]["pos"] = list(ctf.S["flags"][0]["pos"])          # home, own flag there
        out = ctf.tick([P(NAF), P(EDEN)])
        self.assertEqual([m[0] for m in out], [0xB1, 0x3E, 0xCD, 0xAD, 0xAD, 0x98, 0xD2, 0xD2])

    def test_off_as_before(self):
        self.settings["ctf_event_drone_packets"] = False
        self.assertEqual([m[0] for m in self.take()], [0xB5, 0xCD, 0xAD, 0x98, 0xB4])


if __name__ == "__main__":
    unittest.main()
