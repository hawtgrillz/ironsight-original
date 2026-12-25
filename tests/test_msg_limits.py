# SPDX-License-Identifier: AGPL-3.0-only
"""How often one game may send (Dec 24, security audit), and a thread that can't be started doesn't close a port."""
import os
import socket
import struct
import sys
import threading
import time
import types
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import login_flow as lf, tlsserver  # noqa: E402

ME, DRONE, L = 0x401, 0x7A1, b"L" * 16


class Limits(unittest.TestCase):
    def setUp(self):
        self.ms, self.log, self.t = {"msg_limits": True}, [], 1000.0
        self.sess = types.SimpleNamespace(launch_id=L, account_id=1)
        me = types.SimpleNamespace(launch_id=L, account_id=1, entity=ME, team=1, session=self.sess)
        for obj, name, fn in ((lf, "match_settings", lambda: self.ms),
                              (lf, "_log_event", lambda ev, **kw: ev == "player_msg_refused" and self.log.append((kw["op"], kw["why"]))),
                              (lf.matchstate, "MATCH", lf.matchstate.Match(players={L: me}))):
            p = mock.patch.object(obj, name, fn)
            p.start()
            self.addCleanup(p.stop)
        for d, new in ((lf._RATES, {}), (lf._MSG_REFUSED, {}), (lf.drones._OBJ, {DRONE: {"owner": ME, "drone": 9, "called": True}})):
            p = mock.patch.dict(d, new, clear=True)
            p.start()
            self.addCleanup(p.stop)

    def burst(self, check, payload, n, seconds=0.0):
        """How many of n messages, evenly over so many seconds, get through."""
        real, got = lf._too_often, 0
        for i in range(n):
            at = self.t + seconds * i / max(1, n)
            with mock.patch.object(lf, "_too_often", lambda launch, kind, limit: real(launch, kind, limit, at)):
                got += not check(self.sess, payload)
        self.t += seconds + 1000.0
        return got

    def test_the_busiest_real_games_lose_nothing(self):
        # (busiest second, 5 seconds, minute of one game: our logs and the official recordings)
        for check, payload, peaks in (
                (lf._udp_too_often, b"\x84" + bytes(30), (128, 395, 3882)), (lf._tcp_too_often, b"\x8f" + bytes(55), (168, 605, 844)),
                (lf._tcp_too_often, b"\xe0" + bytes(12), (251, 614, 2646)), (lf._udp_too_often, b"\x9d" + bytes(51), (18, 29, 36)),
                (lf._udp_too_often, b"\x9b\x01" + struct.pack("<I", ME) + bytes(59), (1, 3, 22)),
                (lf._udp_too_often, b"\x9b\x01" + struct.pack("<I", DRONE) + bytes(59), (24, 24, 27)),
                (lf._tcp_too_often, b"\xa0" + bytes(14), (1, 1, 1)), (lf._udp_too_often, b"\xfa" + bytes(96), (17, 21, 21)),
                (lf._tcp_too_often, b"\x46" + bytes(4), (1, 1, 3)), (lf._tcp_too_often, b"\xb7" + bytes(4), (2, 9, 15)),
                (lf._tcp_too_often, b"\x55" + bytes(19), (1, 2, 7)), (lf._tcp_too_often, b"\x77", (1, 1, 2))):
            for n, s in zip(peaks, (1.0, 5.0, 60.0)):
                # twice as many as ever seen, and all at once after a line that stood still
                self.assertEqual(self.burst(check, payload, 2 * n, s), 2 * n, (payload[:1].hex(), n, s))
                self.assertEqual(self.burst(check, payload, min(n, 605)), min(n, 605), (payload[:1].hex(), n))
        self.assertEqual(self.log, [])

    def test_floods_are_cut(self):
        self.assertLess(self.burst(lf._udp_too_often, b"\x9b\x01" + struct.pack("<I", ME) + bytes(59), 12000, 8.0), 100)
        self.assertEqual(self.burst(lf._tcp_too_often, b"\x46" + bytes(4), 500), 20)
        self.assertLess(self.burst(lf._udp_too_often, b"\x84" + bytes(30), 50000, 5.0), 3100)
        self.assertEqual({why for _op, why in self.log}, {"too often"})
        self.assertEqual(len(self.log), 3)                             # one line each, not one a message

    def test_games_dont_share_a_limit_and_off(self):
        self.burst(lf._tcp_too_often, b"\x46", 500)
        self.t -= 1000.0
        self.sess = types.SimpleNamespace(launch_id=b"M" * 16, account_id=2)
        self.assertEqual(self.burst(lf._tcp_too_often, b"\x46", 5), 5)
        self.ms = {"msg_limits": False}
        self.assertEqual(self.burst(lf._tcp_too_often, b"\x46", 500), 500)

    def test_on_without_a_setting(self):
        self.ms = {}
        with mock.patch.dict(sys.modules):
            del sys.modules["unittest"]
            self.assertTrue(lf._limits_on())
        self.assertFalse(lf._limits_on())

    def test_made_up_objects(self):
        with mock.patch.dict(lf._STATIC, {}, clear=True), mock.patch.object(lf, "STATIC_MOST", 50):
            for i in range(200):
                lf.static_hit(b"\x9d" + struct.pack("<I", ME) + struct.pack("<Q", i + 1) + bytes(39))
            self.assertLessEqual(len(lf._STATIC), 52)


class NoMoreThreads(unittest.TestCase):
    def test_the_port_goes_on(self):
        served = threading.Event()
        srv = tlsserver.ThreadedTLSServer.__new__(tlsserver.ThreadedTLSServer)
        srv._sock = socket.create_server(("127.0.0.1", 0))
        srv._closed, srv._slots = threading.Event(), threading.BoundedSemaphore(2)
        srv._per_address, srv._held, srv._open_lock = 0, {}, threading.Lock()
        srv._serve = lambda raw, peer: (raw.close(), srv._slots.release(), served.set())
        real, left, loop = threading.Thread, [3], threading.Thread(target=srv._accept_loop, daemon=True)

        def thread(*a, **kw):
            if left[0]:
                left[0] -= 1
                raise RuntimeError("can't start new thread")
            return real(*a, **kw)
        with mock.patch.object(tlsserver.threading, "Thread", thread):
            loop.start()
            for _ in range(4):
                socket.create_connection(srv._sock.getsockname()[:2], timeout=2).close()
                time.sleep(0.1)
            self.assertTrue(served.wait(3))
        self.assertTrue(loop.is_alive())
        srv._closed.set()
        socket.create_connection(srv._sock.getsockname()[:2], timeout=2).close()
        loop.join(2)
        srv._sock.close()


if __name__ == "__main__":
    unittest.main()
