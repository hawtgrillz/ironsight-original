# SPDX-License-Identifier: AGPL-3.0-only
"""Character states on the podium (Nov 21, a player 'Podium doesn't show
emotes (again)'). The reclocked
UDP relay went around the podium rules for a finished player (_match_msgs_for);
"reclock_finish_filter" puts it through them, "podium_no_states" sends no C7 at
all once the match is over (official: 0.7 %)."""
from pathlib import Path
import struct
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sightline_dev import login_flow, matchstate  # noqa: E402

# a C7 with one character entry: flags 0x22 (position + 0x20 block), entity, stamp
ENTRY = bytes([0x22]) + struct.pack("<I", 0x221D) + b"\x07" + bytes(25) + bytes(12)
C7 = b"\xc7" + ENTRY


class Other:
    def __init__(self, launch):
        self.launch_id = launch


class PodiumStates(unittest.TestCase):
    def setUp(self):
        self.launch = b"P" * 16
        login_flow._finished.add(self.launch)
        self.addCleanup(login_flow._finished.discard, self.launch)

    def test_no_states_drops_c7_only(self):
        with mock.patch.object(login_flow, "match_settings", return_value={"podium_no_states": True}):
            out = login_flow._match_msgs_for(self.launch, [C7, b"\xa0\x00\x00" + bytes(12)])
        self.assertEqual([m[:1] for m in out], [b"\xa0"])

    def test_without_it_only_positions_go(self):
        with mock.patch.object(login_flow, "match_settings", return_value={}):
            out = login_flow._match_msgs_for(self.launch, [C7])
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0][1] & 0x02, 0)                # the entry lost its position block

    def test_reclocked_relay_goes_through_the_podium_rules(self):
        pushed = []
        lane = mock.Mock()
        lane.push.side_effect = lambda launch, m: pushed.append((launch, m))
        with mock.patch.object(login_flow.lanes, "ACTIVE_UDP_LANE", lane, create=True), \
                mock.patch.object(login_flow.matchstate.MATCH, "others", return_value=[Other(self.launch)]), \
                mock.patch.object(login_flow, "_relay_entries", return_value=C7), \
                mock.patch.object(login_flow, "_udp_for", side_effect=lambda launch, m, key: m), \
                mock.patch.object(login_flow, "match_settings",
                                  return_value={"reclock_finish_filter": True, "podium_no_states": True}):
            login_flow._send_reclocked(b"S" * 16, [(0x221D, ENTRY)], [], b"k")
        self.assertEqual(pushed, [])                           # nothing for the finished player

if __name__ == "__main__":
    unittest.main()
