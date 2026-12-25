# SPDX-License-Identifier: AGPL-3.0-only
"""Progress saves encode only the accounts that changed (Nov 17: the main
server's writer encoded the whole 4.8 MB file on every save, ~65 ms of the
one Python thread running at a time; North America's hits waited behind it)."""
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import progress  # noqa: E402


def make_store():
    d = tempfile.mkdtemp()
    st = progress.Store(os.path.join(d, "progress.json"))
    st._doc = {"v": 1, "season": "s1", "accounts": {
        str(i): {"aid": i, "rev": 1, "xp": i * 10, "owned": [1, 2, 3], "name": "é中"} for i in range(1, 6)}}
    return st


class Cached(unittest.TestCase):
    def test_same_content_as_dumps(self):
        st = make_store()
        text = st._dumps_cached(st._doc, now=1000.0)
        self.assertEqual(json.loads(text), st._doc)
        self.assertEqual(json.loads(text), json.loads(json.dumps(st._doc)))

    def test_only_changed_accounts_encoded_again(self):
        st = make_store()
        st._dumps_cached(st._doc, now=1000.0)
        real = json.dumps
        calls = []

        def spy(obj, *a, **kw):
            calls.append(obj)
            return real(obj, *a, **kw)
        # account 3 changes the way update() changes it: a new copy, rev + 1
        work = json.loads(json.dumps(st._doc["accounts"]["3"]))
        work["xp"] = 999
        work["rev"] += 1
        st.put(3, work)
        with mock.patch.object(progress.json, "dumps", side_effect=spy):
            text = st._dumps_cached(st._doc, now=1010.0)
        encoded_states = [c for c in calls if isinstance(c, dict) and "aid" in c]
        self.assertEqual([c["aid"] for c in encoded_states], [3])
        self.assertEqual(json.loads(text)["accounts"]["3"]["xp"], 999)
        self.assertEqual(json.loads(text), st._doc)

    def test_new_and_removed_accounts(self):
        st = make_store()
        st._dumps_cached(st._doc, now=1000.0)
        st.get(42)                                  # a new account (create=True)
        del st._doc["accounts"]["1"]
        text = st._dumps_cached(st._doc, now=1001.0)
        self.assertEqual(json.loads(text), st._doc)
        self.assertNotIn("1", st._enc)
        self.assertIn("42", st._enc)

    def test_full_encode_again_after_a_while(self):
        st = make_store()
        st._dumps_cached(st._doc, now=1000.0)
        st._doc["accounts"]["2"]["xp"] = 5          # changed in place, no new rev (not the update() way)
        self.assertNotEqual(json.loads(st._dumps_cached(st._doc, now=1001.0))["accounts"]["2"]["xp"], 5)
        later = 1000.0 + progress.ENC_FULL_EVERY + 1
        self.assertEqual(json.loads(st._dumps_cached(st._doc, now=later))["accounts"]["2"]["xp"], 5)

    def test_switch_off_is_plain_dumps(self):
        st = make_store()
        with mock.patch.object(progress, "ENC_CACHE", False):
            self.assertEqual(st._dumps_cached(st._doc, now=1.0), json.dumps(st._doc, separators=(",", ":")))

    def test_flush_writes_the_cached_text(self):
        st = make_store()
        st._dirty_at = 1.0
        self.assertTrue(st.flush())
        with open(st.path, encoding="utf-8") as fh:
            self.assertEqual(json.load(fh), st._doc)
        work = json.loads(json.dumps(st._doc["accounts"]["4"]))
        work["xp"] = 4444
        work["rev"] += 1
        st.put(4, work)
        st._dirty_at = 2.0
        self.assertTrue(st.flush())
        with open(st.path, encoding="utf-8") as fh:
            self.assertEqual(json.load(fh)["accounts"]["4"]["xp"], 4444)

    def test_store_without_cache_fields(self):
        st = make_store()
        del st._enc
        self.assertEqual(json.loads(st._dumps_cached(st._doc, now=5.0)), st._doc)


if __name__ == "__main__":
    unittest.main()
