# SPDX-License-Identifier: AGPL-3.0-only
"""Dec 21 (the public release): a full disk costs the server log lines, not the match being played."""
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sightline_dev.eventlog import EventLog  # noqa: E402


class FullDisk(unittest.TestCase):
    def test_a_write_that_fails_raises_nothing(self):
        with tempfile.TemporaryDirectory() as d:
            log = EventLog(os.path.join(d, "events.jsonl"))
            real = log._file

            class Full:
                closed = False

                def write(self, _text):
                    raise OSError(28, "No space left on device")
            log._file = Full()
            log.write("one")
            log._file = real
            log.write("two")
            log.close()
            with open(os.path.join(d, "events.jsonl"), encoding="utf-8") as fh:
                self.assertEqual([('"two"' in line) for line in fh], [True])

    def test_a_new_file_that_cannot_be_opened_is_opened_at_the_next_line(self):
        from unittest import mock
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "events.jsonl")
            log = EventLog(path, max_mb=0.00001)               # about 10 bytes
            log.CHECK_EVERY = 1
            with mock.patch("builtins.open", side_effect=OSError(24, "Too many open files")):
                log.write("one")                               # moved to .old, and no new file
            log.CHECK_EVERY = 1000
            log.write("two")                                   # (it was ValueError: I/O operation on closed file)
            log.close()
            with open(path, encoding="utf-8") as fh:
                self.assertEqual([('"two"' in line) for line in fh], [True])


if __name__ == "__main__":
    unittest.main()
