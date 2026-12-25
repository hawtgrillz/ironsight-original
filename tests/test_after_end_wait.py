# SPDX-License-Identifier: AGPL-3.0-only
"""Quick Play right after a match ended waits for its players' next match
(Nov 8, Observatory TDM)."""
from pathlib import Path
import sys
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from ironsight_retail.protocol import Frame  # noqa: E402
from sightline_dev import lanes, login_flow as lf, matchstate, bots  # noqa: E402

TDM = 1
OTHER = b"O" * 16


class FakeSession:
    def __init__(self, launch_id, account_id):
        self.launch_id = launch_id
        self.account_id = account_id
        self.pushed = []
        self.push = self.pushed.append


def utf16(text):
    return text.encode("utf-16-le")


class AfterEndWait(unittest.TestCase):
    def setUp(self):
        saved = (lf.match_settings, lf.set_map, lanes.ROUTER, lf.threading.Timer,
                 bots._STATE.get("finished"), dict(lf._MATCH_INFO), dict(matchstate.MATCH.players),
                 set(lf._finished))

        def restore():
            (lf.match_settings, lf.set_map, lanes.ROUTER, lf.threading.Timer,
             bots._STATE["finished"]) = saved[:5]
            lf._MATCH_INFO.clear()
            lf._MATCH_INFO.update(saved[5])
            matchstate.MATCH.players.clear()
            matchstate.MATCH.players.update(saved[6])
            lf._finished.clear()
            lf._finished.update(saved[7])
            lf._standby_started.clear()
            lf._QP.clear()
            for launch in (self.me.launch_id, OTHER):
                lf._match_mode.pop(launch, None)
            lf._PLACED.pop(self.me.account_id, None)
        self.addCleanup(restore)
        self.settings = {"standby_seconds": 5, "quick_lobby": "off"}
        lf.match_settings = lambda: dict(self.settings)
        self.maps = []
        lf.set_map = self.maps.append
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
        self.handler = lf.make_login_handler(None)
        self.me = FakeSession(b"A" * 16, 11)
        lf._match_mode[self.me.launch_id] = TDM
        # the TDM was just decided; its player is on the results
        bots._STATE["finished"] = True
        matchstate.MATCH.players.clear()
        matchstate.MATCH.players[OTHER] = matchstate.Player(OTHER, 12, "Other", 0x402, 1)
        lf._match_mode[OTHER] = TDM
        lf._finished.clear()
        lf._finished.add(OTHER)
        lf._MATCH_INFO.clear()
        lf._MATCH_INFO.update(map=1027, mode=TDM, started_at=time.monotonic() - 600, starter=OTHER,
                              after_over=False)

    def fire(self):
        fns, self.timers[:] = list(self.timers), []
        for fn in fns:
            fn()

    def started_game(self):
        return any(m[:1] == b"\x50" for m in self.me.pushed)

    def others_start_their_next_match(self):
        lf._MATCH_INFO.update(map=1031, mode=TDM, started_at=time.monotonic(), starter=OTHER,
                              after_over=True)
        bots._STATE["finished"] = False            # their match is set up
        lf._finished.discard(OTHER)

    def test_waits_then_goes_into_their_next_match(self):
        list(self.handler(self.me, Frame(0, b"\x46")))
        self.fire()                                   # the room's countdown ends
        self.assertFalse(self.started_game())
        self.assertIn(self.me.launch_id, lf._standby_started)
        self.assertIn(utf16("The last match just ended"), b"".join(self.me.pushed))
        n = len(self.me.pushed)
        self.fire()                                   # still on the results: waits, says nothing new
        self.assertFalse(self.started_game())
        self.assertEqual(len(self.me.pushed), n)
        self.others_start_their_next_match()
        self.fire()
        self.assertTrue(self.started_game())
        self.assertEqual(self.maps[-1], 1031)         # their match's map
        self.assertEqual(lf._MATCH_INFO["starter"], OTHER)   # not a new match of its own

    def test_nobody_on_the_results_starts_at_once(self):
        lf._finished.clear()
        list(self.handler(self.me, Frame(0, b"\x46")))
        self.fire()
        self.assertTrue(self.started_game())
        self.assertNotIn(utf16("The last match just ended"), b"".join(self.me.pushed))

    def test_setting_zero_is_the_old_way(self):
        self.settings["after_end_wait_seconds"] = 0
        list(self.handler(self.me, Frame(0, b"\x46")))
        self.fire()
        self.assertTrue(self.started_game())

    def test_no_place_for_a_minute_back_to_the_lobby(self):
        # Nov 9, a player: once the room's countdown is over the game can't
        # leave it, so a wait with no end was a softlock
        self.settings["slot_wait_max_seconds"] = 1e-6
        list(self.handler(self.me, Frame(0, b"\x46")))
        self.fire()                                    # the countdown's end: waits
        self.assertFalse(self.started_game())
        self.assertNotIn(bytes.fromhex("320200000000"), self.me.pushed)
        time.sleep(0.01)
        self.fire()                                    # still nothing free: back to the lobby
        # the waiting room's view closes on result 2 (Nov 10: it stays on 1)
        self.assertIn(bytes.fromhex("320200000000"), self.me.pushed)
        self.assertIn(utf16("back in the lobby"), b"".join(self.me.pushed))
        self.assertEqual(self.timers, [])              # and no more tries
        self.assertFalse(self.started_game())

    def test_no_waiting_for_players_who_queue_again(self):
        # Nov 18: the last match's players all queued again at once
        # and each waited for the others until the time ran out
        t0 = time.monotonic()
        self.assertTrue(lf._wait_for_next_match(self.me.launch_id, t0, now=t0 + 5))
        lf._standby_started[OTHER] = t0                 # the other one is queueing too
        self.assertFalse(lf._wait_for_next_match(self.me.launch_id, t0, now=t0 + 5))
        self.settings["after_end_skip_queued"] = False
        self.assertTrue(lf._wait_for_next_match(self.me.launch_id, t0, now=t0 + 5))

    def test_the_wait_has_an_end(self):
        t0 = time.monotonic()
        self.assertTrue(lf._wait_for_next_match(self.me.launch_id, t0, now=t0 + 5))
        self.assertFalse(lf._wait_for_next_match(self.me.launch_id, t0, now=t0 + lf.AFTER_END_WAIT_SECONDS + 0.1))
        bots._STATE["finished"] = False                # a match is on: the usual join
        self.assertFalse(lf._wait_for_next_match(self.me.launch_id, t0, now=t0 + 5))


if __name__ == "__main__":
    unittest.main()
