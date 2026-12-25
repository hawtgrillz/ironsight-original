# SPDX-License-Identifier: AGPL-3.0-only
"""The login greeting (26 00): at once for a launch that hasn't been to the
lobby yet, after the short grace for one that has (its match connection
speaks first with EnterGame 77)."""

from __future__ import annotations

from pathlib import Path
import socket
import ssl
import sys
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from ironsight_retail.auth_client import AuthClient  # noqa: E402
from ironsight_retail.protocol import FrameDecoder, encode_frame  # noqa: E402
from ironsight_retail.relay_identity import RelayLane, encode_tcp_preface  # noqa: E402
from sightline_dev import lanes  # noqa: E402
from sightline_dev.auth_server import AuthServer  # noqa: E402
from sightline_dev.certs import ensure_certificate  # noqa: E402
from sightline_dev.eventlog import EventLog  # noqa: E402
from sightline_dev.store import AccountStore  # noqa: E402

GREETING = b"\x26\x00"


def answer(session, frame):
    return [b"\x77ok"] if frame.opcode == 0x77 else []


class Greeting(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        tmp = Path(self.tmp.name)
        self.log = EventLog()
        self.store = AccountStore(tmp / "a.sqlite3")
        auth_cert, auth_key, auth_pin = ensure_certificate(tmp, "auth", ("127.0.0.1",))
        lane_cert, lane_key, _pin = ensure_certificate(tmp, "lanes", ("127.0.0.1",))
        self.auth = AuthServer(self.store, str(auth_cert), str(auth_key), "127.0.0.1", 0, self.log).start()
        self.primary = lanes.TCPLane(self.store, RelayLane.PRIMARY, str(lane_cert), str(lane_key),
                                     "127.0.0.1", 0, self.log, answer, greeting=GREETING).start()
        self.channel = lanes.TCPLane(self.store, RelayLane.CHANNEL, str(lane_cert), str(lane_key),
                                     "127.0.0.1", 0, self.log).start()
        self.cred = AuthClient("127.0.0.1", self.auth.port, auth_pin, timeout=10).register(
            "greet" + str(time.monotonic_ns())[-6:], "pw-greet-1234", "Greeter").credential
        self.conns = []

    def tearDown(self):
        for c in self.conns:
            try:
                c.close()
            except OSError:
                pass
        for s in (self.auth, self.primary, self.channel):
            s.close()
        self.store.close()
        self.tmp.cleanup()

    def connect(self, lane, port, first=b""):
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        conn = ctx.wrap_socket(socket.create_connection(("127.0.0.1", port), timeout=5),
                               server_hostname="game.sightline.internal")
        self.conns.append(conn)
        conn.sendall(encode_tcp_preface(self.cred, lane) + first)
        return conn

    def first_frame(self, conn):
        decoder = FrameDecoder()
        conn.settimeout(5)
        while True:
            got = decoder.feed(conn.recv(4096))
            if got:
                return got[0].payload

    def wait_channel(self):
        end = time.time() + 5
        while self.cred.launch_id not in lanes.CHANNEL_LAUNCHES:
            self.assertLess(time.time(), end, "the channel connection was not seen")
            time.sleep(0.01)

    def test_a_login_is_greeted_at_once(self):
        start = time.monotonic()
        conn = self.connect(RelayLane.PRIMARY, self.primary.port)
        self.assertEqual(self.first_frame(conn), GREETING)
        self.assertLess(time.monotonic() - start, lanes.GREETING_GRACE_SECONDS)

    def test_a_match_connection_after_the_lobby_speaks_first(self):
        self.connect(RelayLane.CHANNEL, self.channel.port)
        self.wait_channel()
        conn = self.connect(RelayLane.PRIMARY, self.primary.port, encode_frame(b"\x77enter"))
        self.assertEqual(self.first_frame(conn), b"\x77ok")         # no greeting first
        self.assertEqual([e for e in self.log.events if e["ev"] == "tcp_client_first"][-1]["lane"],
                         "primary")

    def test_a_silent_connection_after_the_lobby_still_gets_the_greeting(self):
        self.connect(RelayLane.CHANNEL, self.channel.port)
        self.wait_channel()
        start = time.monotonic()
        conn = self.connect(RelayLane.PRIMARY, self.primary.port)
        self.assertEqual(self.first_frame(conn), GREETING)
        self.assertGreaterEqual(time.monotonic() - start, lanes.GREETING_GRACE_SECONDS - 0.05)


if __name__ == "__main__":
    unittest.main()
