# SPDX-License-Identifier: AGPL-3.0-only
"""Nov 9: every login and every match join refused
without a word. The primary lane took 128 connections at once and the old
match connections of players who had played several matches stayed open
(one account held 6), so all 128 slots were taken until two players quit.
Now a new match connection (EnterGame 77 first) closes the account's older
one, the lanes take 1024, and a refused connection is logged (tcp_full)."""

from __future__ import annotations

from pathlib import Path
import socket
import ssl
import sys
import tempfile
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from ironsight_retail.auth_client import AuthClient  # noqa: E402
from ironsight_retail.protocol import encode_frame  # noqa: E402
from ironsight_retail.relay_identity import RelayLane, encode_tcp_preface  # noqa: E402
from sightline_dev import lanes  # noqa: E402
from sightline_dev.auth_server import AuthServer  # noqa: E402
from sightline_dev.certs import ensure_certificate  # noqa: E402
from sightline_dev.eventlog import EventLog  # noqa: E402
from sightline_dev.store import AccountStore  # noqa: E402
from sightline_dev.tlsserver import ThreadedTLSServer  # noqa: E402


def wait_for(pred, seconds=3.0):
    end = time.time() + seconds
    while time.time() < end:
        if pred():
            return True
        time.sleep(0.02)
    return pred()


class Supersede(unittest.TestCase):
    def setUp(self):
        self.addCleanup(setattr, lanes, "HEARTBEAT_SECONDS", lanes.HEARTBEAT_SECONDS)
        lanes.HEARTBEAT_SECONDS = 30.0
        self.addCleanup(setattr, lanes, "SUPERSEDE_MATCH_CONNECTIONS", lanes.SUPERSEDE_MATCH_CONNECTIONS)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.log = EventLog()
        self.store = AccountStore(root / "a.sqlite3")
        self.addCleanup(self.store.close)
        ac, ak, ap = ensure_certificate(root, "auth", ("127.0.0.1",))
        lc, lk, _ = ensure_certificate(root, "lanes", ("127.0.0.1",))
        self.auth = AuthServer(self.store, str(ac), str(ak), "127.0.0.1", 0, self.log).start()
        self.addCleanup(self.auth.close)
        self.lane = lanes.TCPLane(self.store, RelayLane.PRIMARY, str(lc), str(lk), "127.0.0.1", 0,
                                  self.log, lambda session, frame: []).start()
        self.addCleanup(self.lane.close)
        self.ap = ap
        self.creds = {}

    def cred(self, user):
        if user not in self.creds:
            self.creds[user] = AuthClient("127.0.0.1", self.auth.port, self.ap, timeout=10).register(
                user, "pw-super-12345", user.title()).credential
        return self.creds[user]

    def connect(self, user, first: bytes):
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        s = ctx.wrap_socket(socket.create_connection(("127.0.0.1", self.lane.port), timeout=5),
                            server_hostname="x")
        self.addCleanup(s.close)
        s.sendall(encode_tcp_preface(self.cred(user), RelayLane.PRIMARY))
        s.sendall(encode_frame(first))
        return s

    def is_closed(self, s) -> bool:
        s.settimeout(0.05)
        try:
            while True:
                d = s.recv(65536)
                if not d:
                    return True
        except (socket.timeout, ssl.SSLWantReadError):
            return False
        except (OSError, ssl.SSLError):
            return True

    def opened(self):
        return len([e for e in self.log.events if e["ev"] == "tcp_open"])

    def test_a_new_match_connection_closes_the_old_one(self):
        old = self.connect("superone", b"\x77old")
        self.assertTrue(wait_for(lambda: self.opened() == 1))
        time.sleep(0.2)
        self.assertFalse(self.is_closed(old))
        new = self.connect("superone", b"\x77new")
        self.assertTrue(wait_for(lambda: self.is_closed(old)))
        self.assertFalse(self.is_closed(new))
        self.assertTrue(any(e["ev"] == "tcp_superseded" for e in self.log.events))

    def test_lobby_connections_and_other_accounts_stay(self):
        lobby = self.connect("supertwo", b"\x10lobby")       # not EnterGame first
        mine = self.connect("supertwo", b"\x77match")
        other = self.connect("superthree", b"\x77match")
        self.assertTrue(wait_for(lambda: self.opened() == 3))
        time.sleep(0.3)
        for s in (lobby, mine, other):
            self.assertFalse(self.is_closed(s))
        self.assertFalse(any(e["ev"] == "tcp_superseded" for e in self.log.events))

    def test_setting_off(self):
        lanes.SUPERSEDE_MATCH_CONNECTIONS = False
        old = self.connect("superfour", b"\x77old")
        self.assertTrue(wait_for(lambda: self.opened() == 1))
        self.connect("superfour", b"\x77new")
        self.assertTrue(wait_for(lambda: self.opened() == 2))
        time.sleep(0.3)
        self.assertFalse(self.is_closed(old))

    def test_lanes_take_many_more(self):
        self.assertEqual(self.lane._server.max_connections, lanes.LANE_MAX_CONNECTIONS)
        self.assertGreaterEqual(lanes.LANE_MAX_CONNECTIONS, 1024)


class FullIsLogged(unittest.TestCase):
    def test_a_refused_connection_is_reported(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        c, k, _ = ensure_certificate(Path(tmp.name), "lanes", ("127.0.0.1",))
        said = []
        held = []

        def handler(conn, peer):
            held.append(conn)
            time.sleep(1.0)

        srv = ThreadedTLSServer("127.0.0.1", 0, str(c), str(k), handler, max_connections=1,
                                on_full=said.append).start()
        self.addCleanup(srv.close)
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        a = ctx.wrap_socket(socket.create_connection(("127.0.0.1", srv.port), timeout=5), server_hostname="x")
        self.addCleanup(a.close)
        self.assertTrue(wait_for(lambda: held))
        b = socket.create_connection(("127.0.0.1", srv.port), timeout=5)
        self.addCleanup(b.close)
        self.assertTrue(wait_for(lambda: said))
        self.assertEqual(said[0], 1)


if __name__ == "__main__":
    unittest.main()
