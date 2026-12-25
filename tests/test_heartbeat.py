# SPDX-License-Identifier: AGPL-3.0-only
"""The heartbeat (Oct 27, a player's group kicked at every match end): a lane
with nothing to send for HEARTBEAT_SECONDS sends the one-byte 07 the official
server sent every 30-40 s, which the game answers with a 07 of its own. A
lobby connection used to sit silent through a whole match and some players'
networks dropped it; the game then showed "Disconnected from the server"
and closed at the results screen."""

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
from ironsight_retail.protocol import Frame, FrameDecoder, encode_frame  # noqa: E402
from ironsight_retail.relay_identity import RelayLane, encode_tcp_preface  # noqa: E402
from sightline_dev import lanes, login_flow as lf  # noqa: E402
from sightline_dev.auth_server import AuthServer  # noqa: E402
from sightline_dev.certs import ensure_certificate  # noqa: E402
from sightline_dev.eventlog import EventLog  # noqa: E402
from sightline_dev.store import AccountStore  # noqa: E402


class Heartbeat(unittest.TestCase):
    def setUp(self):
        self.addCleanup(setattr, lanes, "HEARTBEAT_SECONDS", lanes.HEARTBEAT_SECONDS)
        lanes.HEARTBEAT_SECONDS = 0.3
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.log = EventLog()
        self.store = AccountStore(root / "a.sqlite3")
        self.addCleanup(self.store.close)
        ac, ak, ap = ensure_certificate(root, "auth", ("127.0.0.1",))
        self.lc, self.lk, _ = ensure_certificate(root, "lanes", ("127.0.0.1",))
        self.auth = AuthServer(self.store, str(ac), str(ak), "127.0.0.1", 0, self.log).start()
        self.addCleanup(self.auth.close)
        self.ap = ap
        self.got = []

    def handler(self, session, frame):
        self.got.append(frame.payload)
        return [b"\x55pong"] if frame.payload[:1] == b"\x10" else []

    def connect(self, lane_kind, user):
        lane = lanes.TCPLane(self.store, lane_kind, str(self.lc), str(self.lk), "127.0.0.1", 0,
                             self.log, self.handler).start()
        self.addCleanup(lane.close)
        cred = AuthClient("127.0.0.1", self.auth.port, self.ap, timeout=10).register(
            user, "pw-beat-12345", user.title()).credential
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        s = ctx.wrap_socket(socket.create_connection(("127.0.0.1", lane.port), timeout=5),
                            server_hostname="x")
        self.addCleanup(s.close)
        s.sendall(encode_tcp_preface(cred, lane_kind))
        return s

    def frames_for(self, s, seconds):
        dec, out, end = FrameDecoder(), [], time.time() + seconds
        s.settimeout(0.1)
        while time.time() < end:
            try:
                d = s.recv(65536)
            except (socket.timeout, ssl.SSLWantReadError):
                continue
            if not d:
                break
            out += [f.payload for f in dec.feed(d)]
        return out

    def test_an_idle_lane_beats(self):
        for kind, user in ((RelayLane.CHANNEL, "beatchan"), (RelayLane.PRIMARY, "beatprim")):
            s = self.connect(kind, user)
            got = self.frames_for(s, 1.2)
            self.assertGreaterEqual(got.count(b"\x07"), 2, (kind, got))
            self.assertEqual(set(got), {b"\x07"})

    def test_traffic_comes_first_and_the_answer_is_taken(self):
        s = self.connect(RelayLane.CHANNEL, "beatbusy")
        s.sendall(encode_frame(b"\x10hello"))
        got = self.frames_for(s, 0.8)
        self.assertEqual(got[0], b"\x55pong")
        self.assertIn(b"\x07", got[1:])
        s.sendall(encode_frame(b"\x07"))              # the game's answer
        self.frames_for(s, 0.4)
        self.assertIn(b"\x07", self.got)
        self.assertEqual([e for e in self.log.events if e["ev"] == "tcp_send_error"], [])


class ResultsGoToThisLaunch(unittest.TestCase):
    """Oct 27: the results push went to three players' older launches,
    whose dead lobby connections lingered 13-17 minutes."""

    class S:
        def __init__(self, aid, launch):
            self.account_id, self.launch_id = aid, launch

    def test_session_of(self):
        old, new, other = self.S(69, b"old"), self.S(69, b"new"), self.S(70, b"x")
        saved = lf._channel_sessions
        self.addCleanup(setattr, lf, "_channel_sessions", saved)
        lf._channel_sessions = lambda: [old, other, new]
        self.assertIs(lf._session_of(69, b"old"), old)
        self.assertIs(lf._session_of(69, b"new"), new)
        self.assertIs(lf._session_of(69), new)            # no launch given: the newest
        self.assertIs(lf._session_of(69, b"gone"), new)   # that launch is gone: the newest
        self.assertIsNone(lf._session_of(71, b"x"))

    def test_the_games_answer_needs_no_reply(self):
        s = self.S(69, b"Q" * 16)
        s.lane, s.pushed = "channel", []
        s.push = s.pushed.append
        out = list(lf.make_login_handler(None)(s, Frame(0, b"\x07")))
        self.assertEqual((out, s.pushed), ([], []))
        lf._live_sessions.pop(id(s), None)


if __name__ == "__main__":
    unittest.main()
