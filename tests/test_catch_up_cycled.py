# SPDX-License-Identifier: AGPL-3.0-only
"""A late joiner's catch-up leaves out the trains' finished runs (map_ambient.cycled_anims
catch_up_skip_cycled; Nov 22, a player: Station's train drove in, vanished, then came again)."""
from pathlib import Path
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sightline_dev import login_flow, map_ambient  # noqa: E402


def ev(name, obj=b"\x01" * 8):
    n = name.encode()
    return b"\x98" + bytes([len(n)]) + n + b"\x00" * 4 + obj + b"\x06" + bytes(30)


class CycledTests(unittest.TestCase):
    def test_station_and_biolab_trains_only(self):
        st = {k[2:].decode() for k in map_ambient.cycled_anims(1024)}
        self.assertEqual(st, {"run_ani_train_anima1", "fin_ani_train_anima1",
                              "run_ani_train_ani2ma2", "fin_ani_train_ani2ma2"})
        self.assertEqual({k[2:].decode() for k in map_ambient.cycled_anims(1015)},
                         {"run_ani_train_anima1", "fin_ani_train_anima1"})
        self.assertEqual(map_ambient.cycled_anims(1009), set())      # Dam's cranes: on its catch_up list
        self.assertEqual(map_ambient.cycled_anims(1003), set())

    def test_catch_up(self):
        run, fin, door = ev("run_ani_train_anima1"), ev("fin_ani_train_anima1"), ev("fin_ani_door1", b"\x02" * 8)
        events = {(1024, b"\x01" * 8, b"ani_run:train"): run, (1024, b"\x01" * 8, b"ani:train"): fin,
                  (1024, b"\x02" * 8, b"ani:door1"): door}
        self.addCleanup(login_flow._MAP_OBJ_EVENTS.clear)
        login_flow._MAP_OBJ_EVENTS.clear()
        login_flow._MAP_OBJ_EVENTS.update(events)
        with mock.patch.object(login_flow, "current_map", return_value=1024), \
                mock.patch.object(map_ambient, "history", return_value=[]), \
                mock.patch.object(login_flow.scp, "active", return_value=False):
            with mock.patch.object(login_flow, "match_settings", return_value={"map_anims": False}):
                self.assertEqual(login_flow.map_catch_up(), [run, fin, door])        # off: as before
            with mock.patch.object(login_flow, "match_settings",
                                   return_value={"map_anims": False, "catch_up_skip_cycled": True}):
                self.assertEqual(login_flow.map_catch_up(), [door])
            # a run still going (its start newer than the last finish) goes alone
            login_flow._MAP_OBJ_EVENTS.clear()
            login_flow._MAP_OBJ_EVENTS.update({(1024, b"\x01" * 8, b"ani:train"): fin,
                                               (1024, b"\x01" * 8, b"ani_run:train"): run,
                                               (1024, b"\x02" * 8, b"ani:door1"): door})
            with mock.patch.object(login_flow, "match_settings",
                                   return_value={"map_anims": False, "catch_up_skip_cycled": True}):
                self.assertEqual(login_flow.map_catch_up(), [run, door])


if __name__ == "__main__":
    unittest.main()
