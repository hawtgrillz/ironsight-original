# SPDX-License-Identifier: AGPL-3.0-only
"""(Dec 13, Station Resource Takeover) a Guard Sentinel rode the lift up with them and shot them in the
car: a mode's own NPC keeps out of elevator cars (bots._npc_off_elevators) unless "npc_elevators" is on."""

from __future__ import annotations

from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sightline_dev import bots  # noqa: E402
from test_bot_elevators import PID, Base  # noqa: E402


class NpcsKeepOut(Base):
    def setUp(self):
        super().setUp()
        saved = bots._STATE.get("npc_elevators", None)
        had = "npc_elevators" in bots._STATE
        self.addCleanup(lambda: bots._STATE.__setitem__("npc_elevators", saved) if had
                        else bots._STATE.pop("npc_elevators", None))
        bots._STATE.pop("npc_elevators", None)

    def npc(self, at, path):
        return {"id": PID, "npc": True, "pos": list(at), "path": list(path), "seg_y": at[1]}

    def test_an_npc_route_leaves_the_car_out(self):
        t = self.e["t"]
        self.assertEqual(bots._route(2, 4, self.npc([1705.0, 302.0, -290.0], [])), [])
        self.assertEqual(bots._route(2, 4, {"id": PID}), [2, 0, 1, t, 3, 4])      # other bots still ride

    def test_an_npc_in_the_car_steps_out_instead_of_riding_along(self):
        nodes = bots._NAV["nodes"]
        self.car.st.update(level="top", moving=True, t0=100.0, dir="up")
        b = self.npc(nodes[1], [1, self.e["t"]])
        self.assertTrue(bots._elevator_step(b, nodes, 100.3))
        self.assertNotIn("elev", b)
        self.assertEqual(b["pos"], list(nodes[self.e["bx_node"]]))
        self.assertEqual(b["path"], [])
        self.assertEqual(self.car.pressed, [])

    def test_an_npc_outside_never_presses(self):
        self.car.st["level"] = "top"
        b = self.npc([1500.0, 302.0, -435.0], [1, self.e["t"], 3])
        self.assertFalse(bots._elevator_step(b, bots._NAV["nodes"], 100.0))
        self.assertEqual(self.car.pressed, [])

    def test_the_setting_lets_them_ride(self):
        bots._STATE["npc_elevators"] = True
        nodes = bots._NAV["nodes"]
        self.car.st.update(level="top", moving=True, t0=100.0, dir="up")
        b = self.npc(nodes[1], [0, 2])
        self.assertTrue(bots._elevator_step(b, nodes, 100.3))
        self.assertEqual(b["elev"]["to"], self.e["t"])
        self.assertEqual(bots._route(2, 4, b), [2, 0, 1, self.e["t"], 3, 4])


if __name__ == "__main__":
    unittest.main()
