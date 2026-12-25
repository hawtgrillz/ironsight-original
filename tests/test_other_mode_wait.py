# SPDX-License-Identifier: AGPL-3.0-only
"""A Quick Play room never goes into another mode's match (Nov 3): their Capture the Flag room ended its countdown 3 s
after a Team Deathmatch room had started a match on the main process, right
after the last match was decided; the busy check took the new match for free,
the only match worker was busy, and their CTF game went into the TDM."""
from pathlib import Path
import sys
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from ironsight_retail.protocol import Frame  # noqa: E402
from sightline_dev import lanes, login_flow as lf, matchstate, bots  # noqa: E402

TDM, CTF = 1, 53


class FakeSession:
    def __init__(self, launch_id, account_id):
        self.launch_id = launch_id
        self.account_id = account_id
        self.pushed = []
        self.push = self.pushed.append


def utf16(text):
    return text.encode("utf-16-le")


class OtherModeWait(unittest.TestCase):
    def setUp(self):
        saved = (lf.match_settings, lf.set_map, lanes.ROUTER, lf.threading.Timer,
                 bots._STATE.get("finished"), dict(lf._MATCH_INFO), dict(matchstate.MATCH.players))

        def restore():
            (lf.match_settings, lf.set_map, lanes.ROUTER, lf.threading.Timer,
             bots._STATE["finished"]) = saved[:5]
            lf._MATCH_INFO.clear()
            lf._MATCH_INFO.update(saved[5])
            matchstate.MATCH.players.clear()
            matchstate.MATCH.players.update(saved[6])
            lf._standby_started.clear()
            lf._QP.clear()
            lf._match_mode.pop(self.me.launch_id, None)
            lf._PLACED.pop(self.me.account_id, None)
        self.addCleanup(restore)
        lf.match_settings = lambda: {"standby_seconds": 5, "quick_lobby": "off"}
        lf.set_map = lambda m: None
        lanes.ROUTER = None
        self.timers = []
        timers = self.timers

        class T:
            def __init__(self, delay, fn):
                timers.append(fn)
                self.daemon = True

            def start(self):
                pass
        lf.threading.Timer = T
        lf._QP.clear()
        lf._standby_started.clear()
        matchstate.MATCH.players.clear()
        self.handler = lf.make_login_handler(None)
        self.me = FakeSession(b"C" * 16, 11)
        lf._match_mode[self.me.launch_id] = CTF
        # the last match is decided, nobody is in a new one yet
        bots._STATE["finished"] = True
        lf._MATCH_INFO.clear()
        lf._MATCH_INFO.update(map=1024, mode=TDM, started_at=time.monotonic() - 600, starter=b"O" * 16,
                              after_over=False)

    def tdm_starts_loading(self):
        lf._MATCH_INFO.update(map=1024, mode=TDM, started_at=time.monotonic(), starter=b"T" * 16,
                              after_over=True)

    def fire(self):
        fns, self.timers[:] = list(self.timers), []
        for fn in fns:
            fn()

    def started(self):
        return lf._MATCH_INFO.get("starter") == self.me.launch_id

    def test_a_new_match_loading_after_the_last_one_ended_is_busy(self):
        self.assertEqual(lf._p0_match(self.me.launch_id, 11), (False, None))
        self.tdm_starts_loading()
        self.assertEqual(lf._p0_match(self.me.launch_id, 11), (True, TDM))
        self.assertEqual(lf._p0_match(b"T" * 16, 12), (False, None))     # its own starter

    def test_ctf_room_waits_while_a_tdm_loads_then_starts_its_own(self):
        list(self.handler(self.me, Frame(0, b"\x46")))
        self.tdm_starts_loading()                         # another room's countdown ended first
        self.fire()                                       # this room's countdown ends
        self.assertFalse(self.started())
        self.assertEqual(lf._match_mode[self.me.launch_id], CTF)
        self.assertIn(self.me.launch_id, lf._standby_started)
        told = b"".join(self.me.pushed)
        self.assertIn(utf16("every other match slot is busy"), told)
        self.assertEqual(len(self.timers), 1)             # it looks again in a few seconds
        n = len(self.me.pushed)
        self.fire()                                       # still loading: waits, says nothing new
        self.assertFalse(self.started())
        self.assertEqual(len(self.me.pushed), n)
        # that match is over now: this room gets its own Capture the Flag match
        lf._MATCH_INFO["started_at"] = time.monotonic() - 600
        self.fire()
        self.assertTrue(self.started())
        self.assertEqual(lf._MATCH_INFO["mode"], CTF)

    def test_same_mode_still_goes_in(self):
        lf._match_mode[self.me.launch_id] = TDM
        list(self.handler(self.me, Frame(0, b"\x46")))
        self.tdm_starts_loading()
        self.fire()
        self.assertNotIn(self.me.launch_id, lf._standby_started)
        self.assertNotIn(utf16("every other match slot is busy"), b"".join(self.me.pushed))

    def test_room_that_counts_down_during_another_modes_match_keeps_its_mode(self):
        # Nov 9, a player: a TDM room's countdown began while
        # the main process played a Team Sniper Match (both workers busy);
        # the countdown's set-up switched the room to that mode before go
        # could wait, so their TDM game went into the Team Sniper Match
        SNIPER = 61
        other = FakeSession(b"S" * 16, 12)
        # another test's entry time for this launch id made the background thread's _reap_silent finish "S" as
        # never heard, and the room then waited for "the next match" instead (Dec 17, full run)
        lf._entered_at.pop(other.launch_id, None)
        lf._udp_seen.pop(other.launch_id, None)
        lf._udp_never_out.discard(other.launch_id)
        lf._finished.discard(other.launch_id)
        matchstate.MATCH.join(other.launch_id, other.account_id, "Sniper", other)
        lf._match_mode[other.launch_id] = SNIPER
        self.addCleanup(lambda: lf._match_mode.pop(other.launch_id, None))
        lf._MATCH_INFO.update(map=1017, mode=SNIPER, started_at=time.monotonic(), starter=other.launch_id,
                              after_over=False)
        lf._match_mode[self.me.launch_id] = TDM
        list(self.handler(self.me, Frame(0, b"\x46")))
        self.assertEqual(lf._match_mode[self.me.launch_id], TDM)
        self.fire()
        self.assertFalse(self.started())
        self.assertEqual(lf._match_mode[self.me.launch_id], TDM)
        self.assertIn(self.me.launch_id, lf._standby_started)
        self.assertIn(utf16("every other match slot is busy"), b"".join(self.me.pushed))

    def test_setting_off_keeps_the_old_join(self):
        lf.match_settings = lambda: {"standby_seconds": 5, "quick_lobby": "off", "other_mode_wait": False}
        list(self.handler(self.me, Frame(0, b"\x46")))
        self.tdm_starts_loading()
        self.fire()
        self.assertNotIn(self.me.launch_id, lf._standby_started)


if __name__ == "__main__":
    unittest.main()
