# SPDX-License-Identifier: AGPL-3.0-only
"""Dec 14 (a player, Oceanfront TDM): a player queued again
right after the end and got a new match on the same server; its map script
started over (the ship back out at sea) and went to the last match's players
on their victory screen and highlight too, so the boat they stood on vanished
and they fell under the map. A finished player of an older match now gets no
map events (login_flow._older_match, NEW_MATCH_MAP_OPS)."""

from pathlib import Path
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import login_flow as lf  # noqa: E402

OLD = b"O" * 8
SHIP = b"\x98\x14run_ani_start_anima2" + bytes(6)
STATE = b"\xc4\x01\x02"
CLOCK = b"\xcb\x00"
CHAT = b"\x3b\x10"


class OldMatch(unittest.TestCase):
    def setUp(self):
        self.settings = {}
        for p in (mock.patch.object(lf, "match_settings", lambda: dict(self.settings)),
                  mock.patch.dict(lf._MATCH_SERIAL, {"n": 5}),
                  mock.patch.dict(lf._JOIN_SERIAL, {}, clear=True)):
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(lf._finished.discard, OLD)
        lf._finished.discard(OLD)

    def test_finished_same_match_keeps_map_events(self):
        lf._JOIN_SERIAL[OLD] = 5
        lf._finished.add(OLD)
        self.assertEqual(lf._match_msgs_for(OLD, [SHIP, STATE, CHAT]), [SHIP, STATE, CHAT])

    def test_finished_older_match_gets_no_map_events(self):
        lf._JOIN_SERIAL[OLD] = 4
        lf._finished.add(OLD)
        self.assertEqual(lf._match_msgs_for(OLD, [SHIP, STATE, CLOCK, CHAT]), [CHAT])

    def test_playing_older_serial_untouched(self):
        lf._JOIN_SERIAL[OLD] = 4          # not finished: nothing changes
        self.assertEqual(lf._match_msgs_for(OLD, [SHIP, CHAT]), [SHIP, CHAT])

    def test_unknown_player_untouched(self):
        lf._finished.add(OLD)
        self.assertEqual(lf._match_msgs_for(OLD, [SHIP]), [SHIP])

    def test_setting_off(self):
        self.settings["old_match_no_map_events"] = False
        lf._JOIN_SERIAL[OLD] = 4
        lf._finished.add(OLD)
        self.assertEqual(lf._match_msgs_for(OLD, [SHIP]), [SHIP])


if __name__ == "__main__":
    unittest.main()
