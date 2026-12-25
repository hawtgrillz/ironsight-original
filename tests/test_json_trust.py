# SPDX-License-Identifier: AGPL-3.0-only
"""Nov 13: match_settings.json was stat'ed hundreds of times a
second under the bots' lock; _load_json_trusted skips the stat
for half a second, and this process's own writes are seen at once."""
import json
import os
import tempfile
import unittest
from unittest import mock

from sightline_dev import login_flow as lf


class Trust(unittest.TestCase):
    def setUp(self):
        self.addCleanup(setattr, lf, "JSON_TRUST_SECONDS", lf.JSON_TRUST_SECONDS)
        lf.JSON_TRUST_SECONDS = 0.5
        fd, self.path = tempfile.mkstemp(suffix=".json")
        os.close(fd)
        self.addCleanup(os.remove, self.path)
        self.addCleanup(lf._JSON_CACHE.pop, self.path, None)
        self.addCleanup(lf._JSON_CHECKED.pop, self.path, None)
        self.write({"map": 1})

    def write(self, data):
        tmp = self.path + ".x"
        with open(tmp, "w") as fh:
            json.dump(data, fh)
        os.replace(tmp, self.path)          # another process's rewrite

    def test_trusted_for_the_window_then_checked(self):
        clock = [100.0]
        with mock.patch.object(lf.time, "monotonic", lambda: clock[0]):
            self.assertEqual(lf._load_json_trusted(self.path, {})["map"], 1)
            self.write({"map": 2})
            clock[0] += 0.2
            self.assertEqual(lf._load_json_trusted(self.path, {})["map"], 1)   # no stat yet
            clock[0] += 0.4
            self.assertEqual(lf._load_json_trusted(self.path, {})["map"], 2)

    def test_untrusted_reads_check_every_time(self):
        self.assertEqual(lf._load_json_cached(self.path, {})["map"], 1)
        self.write({"map": 3})
        self.assertEqual(lf._load_json_cached(self.path, {})["map"], 3)

    def test_own_writes_are_seen_at_once(self):
        clock = [100.0]
        with mock.patch.object(lf.time, "monotonic", lambda: clock[0]):
            self.assertEqual(lf._load_json_trusted(self.path, {})["map"], 1)
            lf._write_json_atomic(self.path, {"map": 4})
            self.assertEqual(lf._load_json_trusted(self.path, {})["map"], 4)

    def test_match_settings_and_set_map(self):
        saved = lf.SETTINGS_PATH
        self.addCleanup(setattr, lf, "SETTINGS_PATH", saved)
        lf.SETTINGS_PATH = self.path
        self.addCleanup(lf._MAP_OVERRIDE.pop, "map", None)
        lf._MAP_OVERRIDE.pop("map", None)
        with mock.patch.object(lf, "WORKER_INDEX", 0):
            self.assertEqual(lf.current_map(), 1)
            lf.set_map(1009)
            self.assertEqual(lf.current_map(), 1009)


if __name__ == "__main__":
    unittest.main()
