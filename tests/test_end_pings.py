# SPDX-License-Identifier: AGPL-3.0-only
"""After a match's end the player's Pingtime ab goes on, as the official server's did: the game plays its highlight from the
messages it has kept, and one that runs out of them before the highlight's end never leaves the end screen."""
import json
import struct
import sys
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import login_flow as lf  # noqa: E402

LAUNCH = b"e" * 16
HOLD_MS, END_MS = 1000, 1000        # 0x140133040: the black fade 1 s after the shown kill, the end 1 s after that


def leaves_the_highlight(kill, messages):
    """The game's playback: does it get past the highlight of a kill at this time (ms), with messages kept at these?"""
    now, end_at, messages = kill - 5000, None, sorted(messages)
    i = 0
    while now < kill + 20000:
        while messages[i] < now:
            i += 1
            if i == len(messages):
                return False                        # stopped, and nothing that sends the game on
        if end_at is None and now > kill + HOLD_MS:
            end_at = now + END_MS
        if end_at is not None and now > end_at:
            return True
        now += 16
    return False


class EndPings(unittest.TestCase):
    def setUp(self):
        self.got = []
        self.p = SimpleNamespace(launch_id=LAUNCH, account_id=7, entity=1,
                                 session=SimpleNamespace(push=lambda m: self.got.append((time.monotonic(), bytes(m)))))
        self.settings = {}
        for name, value in (("match_settings", lambda: dict(self.settings)), ("END_PING_EVERY", 0.02),
                            ("_ping_of", lambda _l: 40)):
            m = mock.patch.object(lf, name, value)
            m.start()
            self.addCleanup(m.stop)
        lf._finished.add(LAUNCH)
        lf._exit_game_at.pop(LAUNCH, None)
        self.addCleanup(lf._finished.discard, LAUNCH)
        self.addCleanup(lf._exit_game_at.pop, LAUNCH, None)
        self.addCleanup(lf._end_ping_runs.pop, LAUNCH, None)

    def quiet(self, limit=3.0):
        until = time.monotonic() + limit
        while LAUNCH in lf._end_ping_runs and time.monotonic() < until:
            time.sleep(0.01)
        self.assertNotIn(LAUNCH, lf._end_ping_runs)
        return len(self.got)

    def test_their_own_ping_goes_on(self):
        self.settings["end_ping_seconds"] = 0.2
        lf._end_pings(self.p)
        self.assertEqual(self.quiet(), 10)
        for _t, m in self.got:
            self.assertEqual((m[:1], struct.unpack_from("<I", m, 1)[0], struct.unpack_from("<I", m, 9)[0]), (b"\xab", 7, 40))

    def test_on_by_default_and_off_with_0(self):
        with mock.patch.object(lf, "END_PING_SECONDS", 0.1):
            lf._end_pings(self.p)
            self.assertEqual(self.quiet(), 5)
        self.got.clear()
        self.settings["end_ping_seconds"] = 0
        lf._end_pings(self.p)
        self.assertEqual(self.quiet(), 0)

    def test_on_in_the_original(self):
        """What a server of the Original starts with (original_settings.json) leaves it on, 12 s, and once a second."""
        self.settings = json.loads(Path(lf.__file__).with_name("original_settings.json").read_text(encoding="utf-8"))
        with mock.patch.object(lf, "END_PING_EVERY", 1.0), mock.patch.object(lf.time, "sleep") as slept:
            lf._end_pings(self.p)
            self.assertEqual(self.quiet(), 12)
        self.assertEqual({c.args[0] for c in slept.call_args_list if c.args[0] >= 0.5}, {1.0})

    def test_not_into_their_next_match_nor_the_lobby(self):
        for leave in (lambda: lf._finished.discard(LAUNCH), lambda: lf._exit_game_at.__setitem__(LAUNCH, time.monotonic())):
            lf._finished.add(LAUNCH)
            self.got.clear()
            self.settings["end_ping_seconds"] = 5
            lf._end_pings(self.p)
            time.sleep(0.1)
            leave()
            n = self.quiet()
            self.assertTrue(0 < n < 50, n)

    def test_an_exit_of_an_earlier_match_doesnt_stop_it(self):
        lf._exit_game_at[LAUNCH] = time.monotonic() - 300
        lf._exit_seen.add(LAUNCH)
        self.addCleanup(lf._exit_seen.discard, LAUNCH)
        self.settings["end_ping_seconds"] = 0.1
        lf._end_pings(self.p)
        self.assertEqual(self.quiet(), 5)

    def test_every_finish_starts_it(self):
        with mock.patch.object(lf, "_end_pings") as pings, mock.patch.object(lf, "_podium_idle_later"), \
                mock.patch.object(lf, "_podium_emotes_later"), mock.patch.object(lf, "WORKER_INDEX", 1), \
                mock.patch.object(lf, "_worker_send_results"):
            lf.results_after_finish(self.p)
        pings.assert_called_once_with(self.p)


class Playback(unittest.TestCase):
    """The rule itself, on what our server sent (Dec 25) and sends now; times in ms after the last kill."""
    def test_the_last_kill_shown_and_silence_after_1600_ms(self):
        self.assertFalse(leaves_the_highlight(0, range(-6000, 1601, 100)))

    def test_with_the_pings(self):
        self.assertTrue(leaves_the_highlight(0, [*range(-6000, 1601, 100), *range(1500, 13500, 1000)]))

    def test_an_earlier_kill_shown_was_fine_before(self):
        self.assertTrue(leaves_the_highlight(-900, range(-6000, 1601, 100)))


if __name__ == "__main__":
    unittest.main()
