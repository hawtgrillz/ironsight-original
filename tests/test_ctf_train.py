# SPDX-License-Identifier: AGPL-3.0-only
"""Capture the Flag on Station: a flag dropped on a running train rides it
(Oct 31, two players: it couldn't be picked up when the train came back)."""

from pathlib import Path
import struct
import sys
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import login_flow  # noqa: E402

ctf = login_flow.ctf
bots = login_flow.bots
hazards = login_flow.hazards

STATION = 1024


class TrainFlag(unittest.TestCase):
    def setUp(self):
        login_flow._ctf_lock.acquire()
        self.addCleanup(login_flow._ctf_lock.release)
        self.addCleanup(ctf.reset)
        self.addCleanup(hazards.reset, None)
        for ent in (0x7101, 0x7102):
            self.addCleanup(bots._PLAYERS.pop, ent, None)
        self.now = time.monotonic()
        hazards.reset(STATION)
        hazards._S["on"][0] = {"start": self.now - 5, "until": self.now - 5 + 17.2, "next": self.now}
        ctf.start_match(STATION)
        box = hazards.HAZARDS[STATION][0]["box"]
        self.centre = box["z0"] + box["speed"] * 5
        bots._PLAYERS[0x7101] = {"team": 1, "pos": [440.0, 400.0, self.centre + 1000]}
        ctf.S["flags"][0].update(state="carried", carrier=0x7101)
        ctf.on_drop(0x7101, ctf.FLAG_SLOT[0])
        ctf.S["dropped_at"][0] -= 5          # past the drop's pickup lock
        self.flag = ctf.S["flags"][0]

    def _later(self, seconds):
        for st in hazards._S["on"].values():
            st["start"] -= seconds
            st["until"] -= seconds
        self.flag["train"]["at"] -= seconds
        self.flag["train"]["run"] -= seconds

    def test_rides_the_train(self):
        self.assertIsNotNone(self.flag.get("train"))
        self._later(3.0)
        where = ctf._flag_pos(self.flag)
        self.assertAlmostEqual(where[2] - self.flag["pos"][2], 3.0 * 1715.0, delta=60.0)
        bots._PLAYERS[0x7102] = {"team": 0, "pos": list(where)}
        out = ctf.on_pickup(0x7102, b"\xb3" + struct.pack("<I", self.flag["obj"]))
        self.assertTrue(out)
        self.assertEqual(self.flag["state"], "home")

    def test_not_from_far_away(self):
        self._later(3.0)
        bots._PLAYERS[0x7102] = {"team": 0, "pos": [440.0, 400.0, self.flag["pos"][2] + 2500]}
        self.assertEqual(ctf.on_pickup(0x7102, b"\xb3" + struct.pack("<I", self.flag["obj"])), [])

    def test_goes_home_after_the_next_pass(self):
        old = self.flag["obj"]
        hazards._S["on"].pop(0)                       # the run ends: off the map
        self.assertEqual(ctf._train_returns(), [])
        self.assertIsNone(ctf._flag_pos(self.flag))
        hazards._S["on"][0] = {"start": time.monotonic(), "until": time.monotonic() + 17.2,
                               "next": time.monotonic()}
        self.assertEqual(ctf._train_returns(), [])    # back in the station with it
        hazards._S["on"].pop(0)                       # and away again
        out = ctf._train_returns()
        self.assertEqual([m[:1] for m in out], [b"\xb8", b"\xb1", b"\x98"])
        self.assertEqual(struct.unpack_from("<I", out[0], 1)[0], old)
        self.assertEqual(self.flag["state"], "home")
        self.assertNotIn("train", self.flag)

    def test_ground_drop_is_not_on_a_train(self):
        bots._PLAYERS[0x7101]["pos"] = [-900.0, 60.0, 0.0]
        self.flag.update(state="carried", carrier=0x7101)
        ctf.on_drop(0x7101, ctf.FLAG_SLOT[0])
        self.assertNotIn("train", self.flag)


if __name__ == "__main__":
    unittest.main()
