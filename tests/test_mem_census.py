# SPDX-License-Identifier: AGPL-3.0-only
"""Dec 4: the memory census lists this server's big module-level containers by size, names and numbers only."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import login_flow as lf  # noqa: E402


class Census(unittest.TestCase):
    def test_shape(self):
        d = lf.mem_census()
        self.assertIn("own_mb", d)
        self.assertTrue(all({"name", "mb", "objects", "len", "cut"} <= set(r) for r in d["top"]))
        self.assertLessEqual(len(d["top"]), 25)

    def test_deep_counts_each_object_once(self):
        shared = list(range(1000))
        seen = set()
        a, _n, _c = lf._deep_mb({"x": shared}, seen)
        b, _n, _c = lf._deep_mb({"y": shared}, seen)
        self.assertLess(b, a)

    def test_parts_and_malloc(self):
        d = lf.mem_census()
        self.assertIn("parts", d)
        self.assertIsInstance(d["malloc"], dict)
        if d["malloc"]:
            self.assertGreaterEqual(d["malloc"]["arena_mb"], d["malloc"]["inuse_mb"] - 0.1)
        for sub in d["parts"].values():
            self.assertTrue(all({"key", "mb", "objects", "cut", "type"} <= set(x) for x in sub))

    def test_trim(self):
        t = lf.mem_trim()
        self.assertTrue("after_mb" in t or "error" in t)

    def test_limit(self):
        _mb, n, cut = lf._deep_mb(list(range(100)), set(), limit=10)
        self.assertTrue(cut)


if __name__ == "__main__":
    unittest.main()
