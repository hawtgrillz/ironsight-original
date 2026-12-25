# SPDX-License-Identifier: AGPL-3.0-only
"""progress.data() and progress._match_settings() trust their last file
check for TRUST_SECONDS (lock_held on North America, Nov 13: their os.stat
calls were 61% of the server lock's held samples)."""
import json
import os
import tempfile
import unittest
from unittest import mock

from sightline_dev import progress


class Trust(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.settings = os.path.join(self.dir.name, "match_settings.json")
        with open(self.settings, "w") as fh:
            json.dump({"progression": {"x": 1}}, fh)
        saved = (progress.SETTINGS_PATH, dict(progress._settings_cache), dict(progress._CHECKED))

        def restore():
            progress.SETTINGS_PATH = saved[0]
            progress._settings_cache.clear()
            progress._settings_cache.update(saved[1])
            progress._CHECKED.clear()
            progress._CHECKED.update(saved[2])
        self.addCleanup(restore)
        progress.SETTINGS_PATH = self.settings
        self.stats = 0
        real = os.stat

        def counting(path, *a, **k):
            self.stats += 1
            return real(path, *a, **k)
        p = mock.patch.object(progress.os, "stat", side_effect=counting)
        p.start()
        self.addCleanup(p.stop)

    def write(self, value):
        with open(self.settings, "w") as fh:
            json.dump({"progression": {"x": value}}, fh)
        st = os.stat(self.settings)
        os.utime(self.settings, ns=(st.st_atime_ns, st.st_mtime_ns + 10_000_000))

    def test_settings_checked_once_per_window(self):
        clock = [100.0]
        with mock.patch.object(progress.time, "monotonic", side_effect=lambda: clock[0]):
            self.assertEqual(progress._match_settings()["progression"]["x"], 1)
            first = self.stats
            for _ in range(50):
                progress._match_settings()
            self.assertEqual(self.stats, first)            # no stat inside the window
            self.write(2)
            self.assertEqual(progress._match_settings()["progression"]["x"], 1)
            clock[0] += progress.TRUST_SECONDS + 0.01
            self.assertEqual(progress._match_settings()["progression"]["x"], 2)

    def test_another_settings_path_is_read_at_once(self):
        clock = [200.0]
        with mock.patch.object(progress.time, "monotonic", side_effect=lambda: clock[0]):
            self.assertEqual(progress._match_settings()["progression"]["x"], 1)
            other = os.path.join(self.dir.name, "other.json")
            with open(other, "w") as fh:
                json.dump({"progression": {"x": 9}}, fh)
            progress.SETTINGS_PATH = other
            self.assertEqual(progress._match_settings()["progression"]["x"], 9)

    def test_game_data_checked_once_per_window(self):
        progress._CHECKED.pop(progress.DATA_PATH, None)
        clock = [300.0]
        with mock.patch.object(progress.time, "monotonic", side_effect=lambda: clock[0]):
            doc = progress.data()
            self.assertTrue(doc)
            n = self.stats
            for _ in range(50):
                self.assertIs(progress.data(), doc)
            self.assertEqual(self.stats, n)
            clock[0] += progress.TRUST_SECONDS + 0.01
            self.assertIs(progress.data(), doc)            # same file: same doc
            self.assertEqual(self.stats, n + 1)


if __name__ == "__main__":
    unittest.main()
