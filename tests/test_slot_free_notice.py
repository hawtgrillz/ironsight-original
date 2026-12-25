# SPDX-License-Identifier: AGPL-3.0-only
"""Nov 17 (a player): once someone found
every match slot busy, the lobby hears when one frees up (login_flow._slot_notice_pump, match_settings
"slot_free_notice")."""

from pathlib import Path
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import login_flow as lf  # noqa: E402


class Sess:
    lane = "channel"

    def __init__(self, aid, launch):
        self.account_id, self.launch_id, self.got = aid, launch, []

    def push(self, m):
        self.got.append(m)


class Notice(unittest.TestCase):
    def setUp(self):
        self.settings = {"slot_free_notice": True}
        self.free = True
        self.lobby = Sess(11, b"L" * 8)
        self.playing = Sess(12, b"P" * 8)
        self.assigned = {}
        patches = [
            mock.patch.object(lf, "match_settings", lambda: dict(self.settings)),
            mock.patch.object(lf, "_slot_free_now", lambda: self.free),
            mock.patch.object(lf, "_channel_sessions", lambda: [self.lobby, self.playing]),
            mock.patch.object(lf, "_in_a_match", lambda launch: launch == self.playing.launch_id),
            mock.patch.object(lf, "_log_event", lambda *a, **k: None),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        saved = dict(lf._SLOT_NOTICE)
        self.addCleanup(lambda: (lf._SLOT_NOTICE.clear(), lf._SLOT_NOTICE.update(saved)))
        lf._SLOT_NOTICE.clear()

    def line(self):
        return lf._server_line(lf.SLOT_FREE_LINE)

    def test_nobody_waited_nothing_said(self):
        self.assertEqual(lf._slot_notice_pump(now=1000.0), [])
        self.assertEqual(self.lobby.got, [])

    def test_lobby_told_once_slot_frees(self):
        lf._want_slot(77)
        self.free = False
        self.assertEqual(lf._slot_notice_pump(now=lf.time.monotonic()), [])     # still busy
        self.free = True
        told = lf._slot_notice_pump(now=lf.time.monotonic())
        self.assertEqual(told, [11])
        self.assertEqual(self.lobby.got, [self.line()])
        self.assertEqual(self.playing.got, [])                                   # in a match: not told
        lf._want_slot(78)
        self.assertEqual(lf._slot_notice_pump(now=lf.time.monotonic()), [])     # not again within the gap
        self.assertEqual(lf._slot_notice_pump(now=lf.time.monotonic() + lf.SLOT_NOTICE_GAP + 1), [11])

    def test_old_demand_forgotten(self):
        lf._SLOT_NOTICE["wanted"] = {77: 0.0}
        self.assertEqual(lf._slot_notice_pump(now=lf.SLOT_NOTICE_WINDOW + 5.0), [])
        self.assertEqual(lf._SLOT_NOTICE["wanted"], {})

    def test_switch_off(self):
        self.settings["slot_free_notice"] = False
        lf._want_slot(77)
        self.assertEqual(lf._slot_notice_pump(now=lf.time.monotonic()), [])
        self.assertEqual(self.lobby.got, [])

    def test_line_fits_chat(self):
        self.assertLessEqual(len(lf.SLOT_FREE_LINE), 127)


class FreeNow(unittest.TestCase):
    def test_no_match_here(self):
        with mock.patch.object(lf, "_running_mode", lambda l: None), mock.patch.object(lf, "_live_match", lambda l: None):
            self.assertTrue(lf._slot_free_now())

    def test_busy_here_worker_free_or_not(self):
        with mock.patch.object(lf, "_running_mode", lambda l: 1), mock.patch.object(lf, "_live_match", lambda l: None):
            with mock.patch.object(lf, "_free_worker", lambda: 2):
                self.assertTrue(lf._slot_free_now())
            with mock.patch.object(lf, "_free_worker", lambda: None):
                self.assertFalse(lf._slot_free_now())


if __name__ == "__main__":
    unittest.main()
