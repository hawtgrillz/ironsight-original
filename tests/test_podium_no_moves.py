# SPDX-License-Identifier: AGPL-3.0-only
"""Nov 17 (a player, Free For All: the third place stood right
behind them on their podium, doing their emote): once a player's match is over
(FinishGame sent), the C7 states passed on to them lose their position
block, so nobody's podium character is moved off its spot
(login_flow._without_positions, match_settings "podium_no_moves")."""

from pathlib import Path
import struct
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import login_flow as lf  # noqa: E402

LAUNCH = b"L" * 8


def entry(flags, ent, stamp=7):
    blocks = b""
    for bit, n in lf._STATE_BLOCKS:
        if flags & bit:
            blocks += bytes([bit]) * n
    return bytes([flags]) + struct.pack("<I", ent) + bytes([stamp]) + blocks


class Strip(unittest.TestCase):
    def test_position_block_goes_the_rest_stays(self):
        msg = b"\xc7" + entry(0x22, 1001) + entry(0x02, 1002) + entry(0x20, 1003)
        out = lf._without_positions(msg)
        self.assertEqual(out, b"\xc7" + entry(0x20, 1001) + entry(0x20, 1003))

    def test_only_positions_nothing_left(self):
        self.assertEqual(lf._without_positions(b"\xc7" + entry(0x02, 5)), b"")

    def test_all_blocks(self):
        out = lf._without_positions(b"\xc7" + entry(0x2E, 9))
        self.assertEqual(out, b"\xc7" + entry(0x2C, 9))

    def test_unparsed_tail_kept(self):
        msg = b"\xc7" + entry(0x02, 1) + b"\x41\x00\x00"
        self.assertEqual(lf._without_positions(msg), b"\xc7\x41\x00\x00")


class ForFinished(unittest.TestCase):
    def setUp(self):
        self.settings = {}
        p = mock.patch.object(lf, "match_settings", lambda: dict(self.settings))
        p.start()
        self.addCleanup(p.stop)
        self.addCleanup(lf._finished.discard, LAUNCH)
        lf._finished.discard(LAUNCH)

    def test_playing_gets_everything(self):
        msg = b"\xc7" + entry(0x22, 1001)
        self.assertEqual(lf._match_msgs_for(LAUNCH, [msg]), [msg])

    def test_finished_gets_no_positions(self):
        lf._finished.add(LAUNCH)
        msgs = [b"\xc7" + entry(0x22, 1001), b"\xc7" + entry(0x02, 1002), b"\xa0\x00\x00"]
        self.assertEqual(lf._match_msgs_for(LAUNCH, msgs), [b"\xc7" + entry(0x20, 1001), b"\xa0\x00\x00"])

    def test_switch_off(self):
        lf._finished.add(LAUNCH)
        self.settings["podium_no_moves"] = False
        msg = b"\xc7" + entry(0x22, 1001)
        self.assertEqual(lf._match_msgs_for(LAUNCH, [msg]), [msg])


if __name__ == "__main__":
    unittest.main()
