# SPDX-License-Identifier: AGPL-3.0-only
"""Every CTF note goes into the event log too (Dec 12, a player, Mart 'couldn't take the flag'): a regional
server's notes weren't exported, only a real player's pickups, so bot takes, drops and captures couldn't be seen."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import login_flow  # noqa: E402

ctf = login_flow.ctf


class NoteEvents(unittest.TestCase):
    def test_login_flow_sets_the_hook(self):
        self.assertIsNotNone(ctf.NOTE_HOOK)

    def test_note_reaches_hook_without_a_log_file(self):
        seen, old, old_path = [], ctf.NOTE_HOOK, ctf.LOG_PATH
        try:
            ctf.NOTE_HOOK, ctf.LOG_PATH = seen.append, None
            ctf.note("flag 0 dropped by 0x2201 at [1, 2, 3]")
        finally:
            ctf.NOTE_HOOK, ctf.LOG_PATH = old, old_path
        self.assertEqual(seen, ["flag 0 dropped by 0x2201 at [1, 2, 3]"])

    def test_a_failing_hook_is_ignored(self):
        old = ctf.NOTE_HOOK
        try:
            ctf.NOTE_HOOK = lambda text: 1 / 0
            ctf.note("x")
        finally:
            ctf.NOTE_HOOK = old


if __name__ == "__main__":
    unittest.main()
