# SPDX-License-Identifier: AGPL-3.0-only
"""An update while people play, and the memory count, don't stop the server (Dec 24; one server Dec 23)."""
import importlib
import os
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from sightline_dev import hotreload, login_flow as lf   # noqa: E402
from sightline_dev.eventlog import EventLog   # noqa: E402


class Reload(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "rules_for_a_test.py"
        sys.path.insert(0, tmp.name)
        self.addCleanup(sys.path.remove, tmp.name)
        self.addCleanup(sys.modules.pop, "rules_for_a_test", None)
        self.write(1, 1000)
        self.module = importlib.import_module("rules_for_a_test")
        p = mock.patch.object(hotreload, "_STATE", {"module": self.module, "mtime": 1000.0, "generation": 0})
        p.start()
        self.addCleanup(p.stop)
        self.log = EventLog(None)

    def write(self, n, mtime, extra=""):
        self.path.write_text(f"N = {n}\ndef make_login_handler(store): return N\n{extra}")
        os.utime(self.path, (mtime, mtime))

    def wait(self, n):
        end = time.monotonic() + 30
        while time.monotonic() < end:
            module, _gen = hotreload._current_module(self.log)
            if module.N == n:
                return
            time.sleep(0.02)
        self.fail("the new rules never came")

    def test_the_old_rules_go_on_until_the_new_ones_are_translated(self):
        go = threading.Event()
        real = hotreload.subprocess.run

        def slow(*a, **k):
            go.wait(20)
            return real(*a, **k)
        with mock.patch.object(hotreload.subprocess, "run", slow):
            self.write(2, 2000)
            for _ in range(5):
                begun = time.monotonic()
                self.assertEqual(hotreload._current_module(self.log)[0].N, 1)
                self.assertLess(time.monotonic() - begun, 0.5)
            self.assertEqual(sum(t.name == "translate-rules" for t in threading.enumerate()), 1)
            go.set()
            self.wait(2)
        self.assertTrue(list((self.path.parent / "__pycache__").glob("rules_for_a_test.*.pyc")))
        self.assertEqual([e["ev"] for e in self.log.events], ["rules_reloaded"])

    def test_without_the_other_process_it_reloads_as_ever(self):
        with mock.patch.object(hotreload.subprocess, "run", side_effect=OSError):
            self.write(3, 3000)
            self.wait(3)

    def test_a_broken_edit_keeps_the_old_rules(self):
        self.write(4, 4000, "def broken(:\n")
        end = time.monotonic() + 30
        while not self.log.events and time.monotonic() < end:
            self.assertEqual(hotreload._current_module(self.log)[0].N, 1)
            time.sleep(0.02)
        self.assertEqual([e["ev"] for e in self.log.events], ["rules_reload_failed"])
        self.write(5, 5000)
        self.wait(5)


class Census(unittest.TestCase):
    def test_only_while_nobody_plays(self):
        token, slept, counted = object(), [], []
        plays = [{7: "match"}, {}]

        def sleep(seconds):
            slept.append(seconds)
            if len(slept) == 2:
                lf._KEEP["mem_census_token"] = None
        with mock.patch.dict(lf._KEEP, {"mem_census_token": token}), \
                mock.patch.object(lf, "match_settings", lambda: {"mem_census": True}), \
                mock.patch.object(lf.matchstate.MATCH, "players", {}), \
                mock.patch.object(lf.restart_gate, "people", lambda _lf: plays[len(slept)]), \
                mock.patch.object(lf, "mem_census", lambda: counted.append(len(slept)) or {}), \
                mock.patch.object(lf, "SETTINGS_PATH", os.path.join(tempfile.gettempdir(), "x", "s.json")), \
                mock.patch.object(lf, "_log_error"), mock.patch.object(lf.time, "sleep", sleep):
            lf._mem_census_loop(token)
        self.assertEqual((counted, slept), ([1], [lf.MEM_CENSUS_LOOK, lf.MEM_CENSUS_EVERY]))

    def test_when_it_can_not_tell_it_waits(self):
        with mock.patch.object(lf.restart_gate, "people", side_effect=RuntimeError):
            self.assertFalse(lf._nobody_plays())


if __name__ == "__main__":
    unittest.main()
