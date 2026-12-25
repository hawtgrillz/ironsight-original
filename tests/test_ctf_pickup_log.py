# SPDX-License-Identifier: AGPL-3.0-only
"""A real player's flag pickups are logged with their outcome (Nov 22): ctf.EVENT_HOOK ("ctf_pickup" in login_flow), and the
refusals that used to say nothing (an old flag object, a carried flag, dropped under a second ago) get a note."""
from pathlib import Path
import struct
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import login_flow  # noqa: E402

ctf = login_flow.ctf
bots = login_flow.bots
try:
    from test_ctf import hold_ctf_pump
except ImportError:
    from tests.test_ctf import hold_ctf_pump

NAF, EDEN, BOT = 0x401, 0x411, 0x2201


def b3(obj):
    return b"\xb3" + struct.pack("<I", obj)


class PickupLog(unittest.TestCase):
    def setUp(self):
        hold_ctf_pump(self)
        bots._PLAYERS.clear()
        self.addCleanup(bots._PLAYERS.clear)
        bots._STATE["object"] = 1000
        ctf.start_match(1006)
        self.addCleanup(ctf.reset)
        self.events = []
        saved = ctf.EVENT_HOOK
        self.addCleanup(setattr, ctf, "EVENT_HOOK", saved)
        ctf.EVENT_HOOK = lambda **kw: self.events.append(kw)
        bots._PLAYERS[NAF] = {"team": 0, "dead": False, "pos": [0, 0, 0]}
        bots._PLAYERS[EDEN] = {"team": 1, "dead": False, "pos": [0, 0, 0]}

    def outcomes(self):
        return [e["outcome"] for e in self.events]

    def test_hook_is_set_by_login_flow(self):
        import inspect
        self.assertIn("ctf_pickup", inspect.getsource(login_flow).split("ctf.EVENT_HOOK = ", 1)[1].split("\n", 1)[0])

    def test_take_and_return_logged(self):
        bots._PLAYERS[NAF]["pos"] = list(ctf.S["flags"][1]["pos"])
        self.assertTrue(ctf.on_pickup(NAF, b3(ctf.S["flags"][1]["obj"])))
        bots._PLAYERS[NAF]["pos"] = [100, 50, 200]
        ctf.on_death(NAF, EDEN)
        ctf.S.setdefault("dropped_at", {})[1] = -1e9          # past the drop lock
        bots._PLAYERS[EDEN]["pos"] = [100, 50, 200]
        self.assertTrue(ctf.on_pickup(EDEN, b3(ctf.S["flags"][1]["obj"])))
        self.assertEqual(self.outcomes(), ["take", "return"])
        self.assertEqual(self.events[0]["state"], "home")
        self.assertEqual(self.events[1]["entity"], EDEN)

    def test_too_far_says_how_far(self):
        home = ctf.S["flags"][1]["pos"]
        bots._PLAYERS[NAF]["pos"] = [home[0] + 900, home[1], home[2]]
        self.assertEqual(ctf.on_pickup(NAF, b3(ctf.S["flags"][1]["obj"])), [])
        self.assertEqual(self.outcomes(), ["far"])
        self.assertEqual(self.events[0]["across"], 900)

    def test_an_old_flag_object_is_logged(self):
        old = ctf.S["flags"][1]["obj"]
        bots._PLAYERS[NAF]["pos"] = list(ctf.S["flags"][1]["pos"])
        ctf.on_pickup(NAF, b3(old))
        bots._PLAYERS[NAF]["pos"] = [100, 50, 200]
        ctf.on_death(NAF, EDEN)                               # dropped: a new object
        self.assertNotEqual(ctf.S["flags"][1]["obj"], old)
        bots._PLAYERS[EDEN]["pos"] = [100, 50, 200]
        self.assertEqual(ctf.on_pickup(EDEN, b3(old)), [])
        self.assertEqual(self.outcomes(), ["take", "old_object"])
        self.assertEqual(self.events[1]["state"], "dropped")

    def test_carried_and_just_dropped(self):
        obj = ctf.S["flags"][1]["obj"]
        bots._PLAYERS[NAF]["pos"] = list(ctf.S["flags"][1]["pos"])
        ctf.on_pickup(NAF, b3(obj))
        bots._PLAYERS[EDEN]["pos"] = list(ctf.S["flags"][1]["pos"])
        self.assertEqual(ctf.on_pickup(EDEN, b3(obj)), [])     # NAF has it
        bots._PLAYERS[NAF]["pos"] = [100, 50, 200]
        ctf.on_death(NAF, EDEN)
        ctf.S.setdefault("dropped_at", {})[1] = __import__("time").monotonic()
        bots._PLAYERS[EDEN]["pos"] = [100, 50, 200]
        self.assertEqual(ctf.on_pickup(EDEN, b3(ctf.S["flags"][1]["obj"])), [])
        self.assertEqual(self.outcomes(), ["take", "carried", "just_dropped"])

    def test_bots_and_weapons_not_logged(self):
        bots._STATE.setdefault("bots", {})[BOT] = {"id": BOT, "team": 0, "hp": 100, "pos": list(ctf.S["flags"][1]["pos"])}
        self.addCleanup(bots._STATE["bots"].pop, BOT, None)
        ctf.on_pickup(BOT, b3(ctf.S["flags"][1]["obj"]))
        self.assertEqual(ctf.on_pickup(NAF, b3(0x7777)), [])  # a weapon's object
        self.assertEqual(self.events, [])


if __name__ == "__main__":
    unittest.main()
