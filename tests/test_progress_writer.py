# SPDX-License-Identifier: AGPL-3.0-only
"""Nov 9 evening: the main server saves progress from one writer
thread (each save of the whole 3.2 MB file took ~80 ms with the lock held,
inside every region's POST /progress): a change is in memory at once and on
disk within SAVE_DELAY, a burst of changes in one write, a failed write
tried again with nothing lost, and a stop or hot reload writes what waits."""
import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import progress as pg  # noqa: E402


class Writer(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.path = os.path.join(self.tmp, "progress.json")
        self.store = pg.Store(self.path)
        self.saved_delay = pg.SAVE_DELAY
        pg.SAVE_DELAY = 0.05
        self.addCleanup(setattr, pg, "SAVE_DELAY", self.saved_delay)
        self.addCleanup(self.store.stop_writer)
        self.writes = []
        real = self.store._write_text

        def counting(text):
            self.writes.append(len(text))
            real(text)
        self.store._write_text = counting

    def on_disk(self, aid):
        with open(self.path, encoding="utf-8") as fh:
            return json.load(fh)["accounts"].get(str(aid))

    def wait_writes(self, n, timeout=3.0):
        end = time.time() + timeout
        while len(self.writes) < n and time.time() < end:
            time.sleep(0.01)

    def test_without_the_writer_a_change_is_written_at_once(self):
        pg.update(5, lambda st: st.__setitem__("gp", 77), self.store)
        self.assertEqual(self.on_disk(5)["gp"], 77)

    def test_a_burst_goes_in_one_write(self):
        self.store.start_writer()
        for k in range(20):
            pg.update(5, lambda st, k=k: st.__setitem__("gp", k), self.store)
        self.assertEqual(self.store.get(5)["gp"], 19)            # in memory at once
        self.wait_writes(1)
        # (the count goes up as the write starts: under a loaded suite the
        # file came a moment later, FileNotFoundError once, Nov 10)
        end = time.time() + 3
        while not os.path.exists(self.path) and time.time() < end:
            time.sleep(0.02)
        time.sleep(0.2)
        self.assertEqual(len(self.writes), 1)
        self.assertEqual(self.on_disk(5)["gp"], 19)

    def test_a_failed_write_is_tried_again(self):
        self.store.start_writer()
        fail = {"n": 1}
        real = self.store._write_text

        def flaky(text):
            if fail["n"]:
                fail["n"] -= 1
                raise OSError("disk full")
            real(text)
        self.store._write_text = flaky
        errors = []
        saved_hook = pg.ON_SAVE_ERROR
        pg.ON_SAVE_ERROR = errors.append
        self.addCleanup(setattr, pg, "ON_SAVE_ERROR", saved_hook)
        pg.update(6, lambda st: st.__setitem__("gp", 5), self.store)
        end = time.time() + 3
        while not os.path.exists(self.path) and time.time() < end:
            time.sleep(0.02)
        self.assertEqual(self.on_disk(6)["gp"], 5)
        self.assertEqual(len(errors), 1)

    def test_stop_writes_what_waits(self):
        pg.SAVE_DELAY = 30.0                                     # the writer would wait long
        self.store.start_writer()
        pg.update(7, lambda st: st.__setitem__("chips", 3), self.store)
        self.assertFalse(os.path.exists(self.path))
        self.store.stop_writer()
        self.assertEqual(self.on_disk(7)["chips"], 3)
        pg.update(7, lambda st: st.__setitem__("chips", 4), self.store)     # back to at once
        self.assertEqual(self.on_disk(7)["chips"], 4)


if __name__ == "__main__":
    unittest.main()
