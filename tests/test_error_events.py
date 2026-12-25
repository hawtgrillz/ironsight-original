# SPDX-License-Identifier: AGPL-3.0-only
"""Server errors go into the event log too (server_error), Nov 1, so a
health export counts them for Europe as well, at most one per place and
kind every ERROR_EVENT_EVERY seconds."""

from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import login_flow  # noqa: E402


class ErrorEvents(unittest.TestCase):
    def setUp(self):
        self.events = []
        self.saved = (login_flow._log_event, login_flow.ERROR_EVENT_EVERY, login_flow.SND_LOG_PATH)
        login_flow._log_event = lambda ev, **kw: self.events.append((ev, kw))
        login_flow.SND_LOG_PATH = "/dev/null"
        login_flow._error_events.clear()

    def tearDown(self):
        login_flow._log_event, login_flow.ERROR_EVENT_EVERY, login_flow.SND_LOG_PATH = self.saved
        login_flow._error_events.clear()

    def _fail(self, where, exc_type=ValueError):
        try:
            raise exc_type("bad thing")
        except Exception as exc:          # noqa: BLE001
            login_flow._log_error(where, exc)

    def test_one_event_per_place_and_kind(self):
        for _ in range(5):
            self._fail("drone_tick")
        self._fail("drone_tick", KeyError)
        self._fail("map_trigger")
        evs = [kw for ev, kw in self.events if ev == "server_error"]
        self.assertEqual([(e["where"], e["kind"]) for e in evs],
                         [("drone_tick", "ValueError"), ("drone_tick", "KeyError"), ("map_trigger", "ValueError")])
        self.assertIn("test_error_events.py:", evs[0]["at"])
        self.assertEqual(evs[0]["message"], "bad thing")

    def test_the_next_one_says_how_many_were_held_back(self):
        for _ in range(4):
            self._fail("drone_tick")
        login_flow.ERROR_EVENT_EVERY = 0.0
        self._fail("drone_tick")
        evs = [kw for ev, kw in self.events if ev == "server_error"]
        self.assertEqual([e["held_back"] for e in evs], [0, 3])

    def test_a_broken_event_log_never_raises(self):
        def boom(ev, **kw):
            raise OSError("disk full")
        login_flow._log_event = boom
        self._fail("anything")           # no exception out of _log_error


if __name__ == "__main__":
    unittest.main()
