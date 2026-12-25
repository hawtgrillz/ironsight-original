# SPDX-License-Identifier: AGPL-3.0-only
"""tutorial_first_login (menus Dec 18): 23 00 once for a new account."""
import os, sys, tempfile, unittest
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from sightline_dev import login_flow as lf  # noqa: E402

class T(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.saved = (lf.match_settings, lf.progress_state, lf.progress.record_totals, lf.TUTORIAL_PATH)
        self.ms = {"tutorial_first_login": True}
        self.matches = {1: 0, 2: 3}
        lf.match_settings = lambda: self.ms
        lf.progress_state = lambda aid, cached_only=False, fresh=False: {"aid": aid}
        lf.progress.record_totals = lambda st=None: {"matches": self.matches.get(st["aid"], 0)}
        lf.TUTORIAL_PATH = os.path.join(self.tmp, "tutorial_replay.json")
    def tearDown(self):
        lf.match_settings, lf.progress_state, lf.progress.record_totals, lf.TUTORIAL_PATH = self.saved
    def test_new_account_once(self):
        self.assertEqual(lf.tutorial_login(1), [lf.TUTORIAL_LOGIN_MSG])
        self.assertEqual(lf.tutorial_login(1), [])
    def test_played_account_not(self):
        self.assertEqual(lf.tutorial_login(2), [])
    def test_own_keys_are_left_alone(self):
        """The prompt sets all keys to standard: an account whose launcher found keys isn't asked, any other is."""
        out = lf.auth_gate(1, "Zoe", {"action": "register", "own_keys": True})
        self.assertIsNone(out)
        self.assertEqual(lf.tutorial_login(1), [])
        self.assertIsNone(lf.auth_gate(1, "Zoe", {"action": "login", "own_keys": True}))         # each start says it again: no matter
        self.assertEqual(lf._load_json(lf.TUTORIAL_PATH, {}), {"offered": [1]})
        for n, request in enumerate(({"action": "login"}, {"own_keys": False}, {"own_keys": 1}, {"own_keys": "true"}, None, []), 3):
            lf.auth_gate(n, "Zoe", request)
            self.assertEqual(lf.tutorial_login(n), [lf.TUTORIAL_LOGIN_MSG], request)
    def test_own_keys_and_the_players_own_mark(self):
        self.ms = {"tutorial_first_login": True, "tutorial_replay": True}
        lf._write_json_atomic(lf.TUTORIAL_PATH, {"1": int(lf.time.time())})
        lf.auth_gate(1, "Zoe", {"own_keys": True})
        self.assertEqual(lf.tutorial_login(1), [lf.TUTORIAL_LOGIN_MSG])      # !tutorial: they asked for it
    def test_own_keys_with_the_setting_off_write_nothing(self):
        self.ms = {}
        lf.auth_gate(1, "Zoe", {"own_keys": True})
        self.assertFalse(os.path.exists(lf.TUTORIAL_PATH))
    def test_off(self):
        self.ms = {}
        self.assertEqual(lf.tutorial_login(1), [])
    def test_mark_still_works_and_offered_kept(self):
        self.ms = {"tutorial_first_login": True, "tutorial_replay": True}
        self.assertEqual(lf.tutorial_login(1), [lf.TUTORIAL_LOGIN_MSG])      # first login
        lf._write_json_atomic(lf.TUTORIAL_PATH, dict(lf._load_json(lf.TUTORIAL_PATH, {}), **{"2": int(lf.time.time())}))
        self.assertEqual(lf.tutorial_login(2), [lf.TUTORIAL_LOGIN_MSG])      # the !tutorial mark
        self.assertIn(1, lf._load_json(lf.TUTORIAL_PATH, {}).get("offered"))
        self.assertEqual(lf.tutorial_login(1), [])

if __name__ == "__main__":
    unittest.main(argv=[sys.argv[0]])
