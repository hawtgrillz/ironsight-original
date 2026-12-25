# SPDX-License-Identifier: AGPL-3.0-only
"""On a regional server Storage Receive is answered from a background queue
of the player's own, in order (login_flow.receive_storage_from_region; Dec 16,
the server's b7 frames waited 1-7 s on the main server with the player's game stuck)."""

import os
import sys
import threading
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sightline_dev import login_flow as lf  # noqa: E402


class Sess:
    def __init__(self, aid):
        self.account_id = aid
        self.pushed = []
        self.launch_id = b"S" * 16

    def push(self, m):
        self.pushed.append(m)


class Background(unittest.TestCase):
    def setUp(self):
        saved = (lf._KEEP.get("progress_remote"), lf.receive_storage)
        self.addCleanup(lambda: (lf._KEEP.__setitem__("progress_remote", saved[0]),
                                 setattr(lf, "receive_storage", saved[1])))
        lf._KEEP["progress_remote"] = object()
        self.gate = threading.Event()
        self.order = []

        def slow(session, p):
            self.gate.wait(2)
            self.order.append(p[1])
            return [b"\xac\x06" + p[1:2]]
        lf.receive_storage = slow

    def test_answers_at_once_then_pushes_in_order(self):
        s = Sess(77001)
        t0 = time.monotonic()
        for i in (1, 2, 3):
            self.assertEqual(lf.receive_storage_from_region(s, bytes([0xB7, i]) + b"\x00" * 8), [])
        self.assertLess(time.monotonic() - t0, 0.5)
        self.gate.set()
        for _ in range(100):
            if len(s.pushed) == 3:
                break
            time.sleep(0.02)
        self.assertEqual(self.order, [1, 2, 3])
        self.assertEqual([m[2] for m in s.pushed], [1, 2, 3])
        for _ in range(50):
            if 77001 not in lf._STORAGE_Q:
                break
            time.sleep(0.02)
        self.assertNotIn(77001, lf._STORAGE_Q)

    def test_main_server_answers_in_line(self):
        lf._KEEP["progress_remote"] = None
        self.gate.set()
        s = Sess(77002)
        self.assertEqual(lf.receive_storage_from_region(s, bytes([0xB7, 9]) + b"\x00" * 8), [b"\xac\x06\x09"])


if __name__ == "__main__":
    unittest.main()
