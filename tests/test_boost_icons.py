# SPDX-License-Identifier: AGPL-3.0-only
"""Boost icons by the Login Rewards calendar and on the results screen
(Nov 11): BuffInfo 24 with the running boosts' inventory items, laid
out as the official server's (22/83/88/94.rep)."""
import os
import struct
import sys
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import login_flow as lf, progress as pg  # noqa: E402

REC = 8 + 4 + 4 + 96 + 4 + 1 + 8 + 1


def parse_buffinfo(frame):
    """{kind: block} of a BuffInfo frame, as the game reads it."""
    sizes = {0: 0x120, 1: 0x20, 2: 0x40, 3: 0x20}
    assert frame[:1] == b"\x24"
    out, o = {}, 1
    while o + 4 <= len(frame):
        kind = struct.unpack_from("<I", frame, o)[0]
        o += 4
        out[kind] = frame[o:o + sizes[kind]]
        o += sizes[kind]
    assert o == len(frame)
    return out


class BoostIcons(unittest.TestCase):
    def setUp(self):
        self.now = 1_800_000_000
        self.st = {"boosts": {}}
        saved = lf.progress_state
        lf.progress_state = lambda aid, cached_only=False, fresh=False: self.st
        self.addCleanup(setattr, lf, "progress_state", saved)
        saved_ms = lf.match_settings
        self.ms = {}
        lf.match_settings = lambda: dict(saved_ms(), **self.ms)
        self.addCleanup(setattr, lf, "match_settings", saved_ms)

    def test_no_boost_is_the_event_block_alone(self):
        out = lf.boost_icon_frames(7, now=self.now)
        self.assertEqual(len(out), 1)
        blocks = parse_buffinfo(out[0])
        self.assertEqual(list(blocks), [3])
        self.assertEqual(blocks[3], bytes(16) + b"\x01" + bytes(15))   # 71/77.rep

    def test_gp_and_battle_pass_as_88_rep(self):
        self.st["boosts"] = {"gp": self.now + 3600, "bp": self.now + 600, "exp": self.now - 5}
        out = lf.boost_icon_frames(7, now=self.now)
        self.assertEqual([m[:1] for m in out], [b"\xb7", b"\x24"])
        recs = out[0][1:]
        self.assertEqual(len(recs), 2 * REC)
        gp_uid, gp_goods = lf._boost_item_uid(9411)
        bp_uid, _ = lf._boost_item_uid(9629)
        uid, goods, state = struct.unpack_from("<QII", recs, 0)
        self.assertEqual((uid, goods, state), (gp_uid, gp_goods, 3))
        self.assertEqual(gp_goods // 10000, 9411)
        end, _b, start, _c = struct.unpack_from("<IBQB", recs, 16 + 96)
        self.assertEqual(end - start, 3600)                      # the time left, +0x50 - +0x40
        blocks = parse_buffinfo(out[1])
        self.assertEqual(sorted(blocks), [2, 3])
        t, zero, on, exp, gp, bp = struct.unpack_from("<QQBxhhh", blocks[2], 0)
        uids = struct.unpack_from("<5Q", blocks[2], 0x18)
        self.assertEqual((t, zero, on, exp, gp, bp), (self.now, 0, 1, 0, 30, 100))
        self.assertEqual(uids, (0, gp_uid, 0, 0, bp_uid))

    def test_exp_goes_in_the_third_uid(self):
        self.st["boosts"] = {"exp": self.now + 86400, "gp": self.now + 86400}
        out = lf.boost_icon_frames(7, now=self.now)
        blocks = parse_buffinfo(out[1])
        exp, gp, bp = struct.unpack_from("<hhh", blocks[2], 0x12)
        uids = struct.unpack_from("<5Q", blocks[2], 0x18)
        self.assertEqual((exp, gp, bp), (30, 30, 0))              # 22.rep
        self.assertEqual(uids[2], lf._boost_item_uid(9414)[0])
        self.assertEqual(uids[1], lf._boost_item_uid(9411)[0])

    def test_refresh_redraws_the_lobby(self):
        out = lf.boost_icon_frames(7, now=self.now, refresh=True)
        self.assertEqual(out[-1], b"\x6e\x0d" + bytes(16) + b"\x01" + bytes(15))

    def test_setting_off_and_no_progression(self):
        self.ms["boost_icons"] = False
        self.assertEqual(lf.boost_icon_frames(7, now=self.now), [])
        self.ms["boost_icons"] = True
        self.st = None
        self.assertEqual(lf.boost_icon_frames(7, now=self.now), [])

    def test_the_icon_goes_when_the_boost_ends(self):
        self.st["boosts"] = {"gp": time.time() + 30}
        lf.boost_icons_later(7, None)
        timer = lf._boost_icon_timers.get(7)
        self.assertIsNotNone(timer)
        timer.cancel()
        lf._boost_icon_timers.pop(7, None)
        self.st["boosts"] = {"gp": time.time() + 3 * 86400}      # far off: no timer
        lf.boost_icons_later(7, None)
        self.assertNotIn(7, lf._boost_icon_timers)


if __name__ == "__main__":
    unittest.main()
