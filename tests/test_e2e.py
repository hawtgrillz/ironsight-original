# SPDX-License-Identifier: AGPL-3.0-only
"""End-to-end tests that drive the server with the package's own client code."""

from __future__ import annotations

import os
from pathlib import Path
import socket
import ssl
import sys
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from ironsight_retail.auth_client import AuthClient, AuthClientError  # noqa: E402
from ironsight_retail.protocol import FrameDecoder, encode_frame  # noqa: E402
from ironsight_retail.relay_identity import (  # noqa: E402
    RelayDirection,
    RelayLane,
    UDPEnvelopeMode,
    encode_tcp_preface,
    encode_udp_datagram,
    verify_udp_datagram,
)
from sightline_dev.auth_server import AuthServer  # noqa: E402
from sightline_dev import lanes  # noqa: E402
from sightline_dev.certs import ensure_certificate  # noqa: E402
from sightline_dev.eventlog import EventLog  # noqa: E402
from sightline_dev.lanes import TCPLane, UDPLane  # noqa: E402
from sightline_dev.store import AccountStore  # noqa: E402

PACKAGE = Path(os.environ.get(
    "IRONSIGHT_PACKAGE",
    "build/Ironsight-Player-e2e266a948ab930b",
))


def echo_tcp(session, frame):
    return [bytes([(frame.opcode + 1) & 0xFF]) + b"ack:" + frame.payload[1:]]


def echo_udp(session, payload):
    return [b"echo:" + payload]


class ServerCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        tmp = Path(self.tmp.name)
        self.log = EventLog()
        self.store = AccountStore(tmp / "a.sqlite3")
        auth_cert, auth_key, self.auth_pin = ensure_certificate(tmp, "auth", ("127.0.0.1",))
        lane_cert, lane_key, self.lane_pin = ensure_certificate(tmp, "lanes", ("127.0.0.1",))
        self.auth = AuthServer(self.store, str(auth_cert), str(auth_key), "127.0.0.1", 0, self.log).start()
        self.primary = TCPLane(self.store, RelayLane.PRIMARY, str(lane_cert), str(lane_key),
                               "127.0.0.1", 0, self.log, echo_tcp).start()
        self.channel = TCPLane(self.store, RelayLane.CHANNEL, str(lane_cert), str(lane_key),
                               "127.0.0.1", 0, self.log).start()
        self.udp = UDPLane(self.store, "127.0.0.1", 0, self.log, echo_udp).start()
        self.client = AuthClient("127.0.0.1", self.auth.port, self.auth_pin, timeout=10)

    def tearDown(self):
        for s in (self.auth, self.primary, self.channel, self.udp):
            s.close()
        self.store.close()
        self.tmp.cleanup()

    def events(self, name):
        return [e for e in self.log.events if e["ev"] == name]

    def wait_for(self, name, count=1, timeout=5.0):
        end = time.time() + timeout
        while time.time() < end:
            found = self.events(name)
            if len(found) >= count:
                return found
            time.sleep(0.02)
        self.fail(f"timed out waiting for {count} x {name}; saw {[e['ev'] for e in self.log.events]}")

    def tcp(self, port):
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        raw = socket.create_connection(("127.0.0.1", port), timeout=5)
        return ctx.wrap_socket(raw, server_hostname="game.sightline.internal")


class AuthTests(ServerCase):
    def test_register_then_login_round_trip(self):
        reg = self.client.register("alice", "hunter2hunter2", "Alice")
        self.assertEqual(reg.profile.handle, "Alice")
        self.assertEqual(reg.profile.account_id, 1)
        login = self.client.login("alice", "hunter2hunter2")
        self.assertEqual(login.profile.account_id, 1)
        self.assertNotEqual(login.credential.launch_id, reg.credential.launch_id)

    def test_wrong_password_and_unknown_user_fail_the_same_way(self):
        self.client.register("bob", "correct-horse", "Bob")
        with self.assertRaises(AuthClientError) as wrong:
            self.client.login("bob", "nope")
        with self.assertRaises(AuthClientError) as unknown:
            self.client.login("nobody", "nope")
        self.assertEqual(str(wrong.exception), str(unknown.exception))

    def test_duplicate_username_and_handle_rejected(self):
        self.client.register("carol", "pw-carol-1", "Carol")
        with self.assertRaises(AuthClientError):
            self.client.register("carol", "pw-other-1", "Other")
        with self.assertRaises(AuthClientError):
            self.client.register("dave", "pw-dave-1", "carol")

    def test_wrong_certificate_pin_is_refused_before_credentials_are_sent(self):
        bad = AuthClient("127.0.0.1", self.auth.port, "00" * 32, timeout=10)
        with self.assertRaises(AuthClientError):
            bad.register("eve", "pw-eve-123", "Eve")
        self.assertEqual(self.events("auth_ok"), [])

    def test_oversized_request_is_dropped(self):
        conn = self.tcp(self.auth.port)
        conn.sendall(b"x" * 20000)
        conn.settimeout(5)
        try:
            data = conn.recv(100)
        except (ssl.SSLError, OSError):
            data = b""
        self.assertIn(data, (b"", b'{"ok":false}\n'))
        self.assertEqual(self.events("auth_ok"), [])


class TCPLaneTests(ServerCase):
    def launch(self, name="frank"):
        return self.client.register(name, "pw-" + name + "-12", name.title()).credential

    def test_preface_then_frames_are_logged_and_answered(self):
        cred = self.launch()
        conn = self.tcp(self.primary.port)
        conn.sendall(encode_tcp_preface(cred, RelayLane.PRIMARY)
                     + encode_frame(b"\x10hello") + encode_frame(b"\x20", flags=3))
        decoder, replies = FrameDecoder(), []
        conn.settimeout(5)
        while len(replies) < 2:
            replies += decoder.feed(conn.recv(4096))
        self.assertEqual([r.payload for r in replies], [b"\x11ack:hello", b"\x21ack:"])
        frames = self.wait_for("tcp_frame", 2)
        self.assertEqual([f["opcode"] for f in frames], [0x10, 0x20])
        self.assertEqual(frames[1]["flags"], 3)
        self.assertEqual(frames[0]["hex"], b"\x10hello".hex())

    def test_split_and_coalesced_frames_reassemble(self):
        cred = self.launch("gina")
        conn = self.tcp(self.primary.port)
        blob = encode_frame(b"\x01aa") + encode_frame(b"\x02bb")
        conn.sendall(encode_tcp_preface(cred, RelayLane.PRIMARY) + blob[:4])
        time.sleep(0.1)
        conn.sendall(blob[4:])
        self.assertEqual([f["opcode"] for f in self.wait_for("tcp_frame", 2)], [1, 2])

    def test_wrong_lane_bad_key_unknown_launch_and_replay_are_rejected(self):
        cred = self.launch("hank")
        # channel preface sent to the primary listener
        c = self.tcp(self.primary.port)
        c.sendall(encode_tcp_preface(cred, RelayLane.CHANNEL))
        self.wait_for("tcp_rejected", 1)
        # preface built with a different key
        from ironsight_retail.relay_identity import LaunchCredential
        forged = LaunchCredential(cred.launch_id, os.urandom(32), cred.expires_at)
        c = self.tcp(self.primary.port)
        c.sendall(encode_tcp_preface(forged, RelayLane.PRIMARY))
        self.wait_for("tcp_rejected", 2)
        # unknown launch id
        ghost = LaunchCredential(os.urandom(16), os.urandom(32), int(time.time()) + 60)
        c = self.tcp(self.primary.port)
        c.sendall(encode_tcp_preface(ghost, RelayLane.PRIMARY))
        self.wait_for("tcp_rejected", 3)
        # exact replay of a good preface
        wire = encode_tcp_preface(cred, RelayLane.PRIMARY)
        c = self.tcp(self.primary.port)
        c.sendall(wire)
        self.wait_for("tcp_open", 1)
        c2 = self.tcp(self.primary.port)
        c2.sendall(wire)
        self.wait_for("tcp_rejected", 4)
        self.assertEqual(len(self.events("tcp_open")), 1)

    def test_a_pc_clock_a_minute_slow_still_connects(self):
        # Oct 24: a player's PC clock was ~40 s slow; the 30 s window turned the
        # game away and it sat on the title screen with a spinner
        cred = self.launch("kate")
        c = self.tcp(self.primary.port)
        c.sendall(encode_tcp_preface(cred, RelayLane.PRIMARY, timestamp=int(time.time()) - 60))
        self.wait_for("tcp_open", 1)
        self.assertEqual(self.events("tcp_rejected"), [])

    def test_a_clock_hours_off_is_rejected_and_the_offset_logged(self):
        cred = self.launch("lena")
        c = self.tcp(self.primary.port)
        c.sendall(encode_tcp_preface(cred, RelayLane.PRIMARY, timestamp=int(time.time()) - 3 * 3600))
        rej = self.wait_for("tcp_rejected", 1)[0]
        self.assertTrue(rej["reason"])
        self.assertAlmostEqual(rej["clock_offset_s"], -3 * 3600, delta=5)
        self.assertEqual(self.events("tcp_open"), [])

    def test_malformed_frame_closes_connection(self):
        cred = self.launch("ivy")
        conn = self.tcp(self.primary.port)
        conn.sendall(encode_tcp_preface(cred, RelayLane.PRIMARY) + b"\x00\x00\x00")
        self.wait_for("tcp_bad_frame", 1)

    def test_channel_lane_logs_without_replying(self):
        cred = self.launch("jack")
        conn = self.tcp(self.channel.port)
        conn.sendall(encode_tcp_preface(cred, RelayLane.CHANNEL) + encode_frame(b"\x05x"))
        frame = self.wait_for("tcp_frame", 1)[0]
        self.assertEqual((frame["lane"], frame["opcode"]), ("channel", 5))


class UDPLaneTests(ServerCase):
    def test_encrypted_datagram_is_logged_and_reply_verifies(self):
        cred = self.client.register("kim", "pw-kim-12345", "Kim").credential
        epoch = os.urandom(16)
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.settimeout(5)
        wire = encode_udp_datagram(cred, 1, RelayDirection.CLIENT_TO_SERVER, b"ping",
                                   mode=UDPEnvelopeMode.ENCRYPTED_V2, nonce_epoch=epoch)
        sock.sendto(wire, ("127.0.0.1", self.udp.port))
        reply, _ = sock.recvfrom(65535)
        env = verify_udp_datagram(reply, cred, expected_mode=UDPEnvelopeMode.ENCRYPTED_V2,
                                  expected_direction=RelayDirection.SERVER_TO_CLIENT)
        self.assertEqual(env.payload, b"echo:ping")
        self.assertEqual(env.nonce_epoch, epoch)  # the relay requires the echoed epoch
        self.assertGreater(env.sequence, 0)      # from the clock on, not from 1 (lanes._UDPState)
        self.assertEqual(self.wait_for("udp_datagram")[0]["hex"], b"ping".hex())

    def test_a_new_password_ends_the_session_and_a_restart_does_not(self):
        """(Dec 23, the security audit) Whoever was in the game with the old password played on until they left. And the
        server's packets after a restart have higher numbers than before it: launchers refuse lower ones."""
        creds = {n: self.client.register(n, "pw-" + n + "-12345", n.title()).credential for n in ("nora", "otto")}
        conns, socks = {}, {}

        def ask(name, seq):
            socks[name].sendto(encode_udp_datagram(creds[name], seq, RelayDirection.CLIENT_TO_SERVER, b"hi",
                               mode=UDPEnvelopeMode.ENCRYPTED_V2, nonce_epoch=epoch), ("127.0.0.1", self.udp.port))
            try:
                reply = socks[name].recvfrom(65535)[0]
            except TimeoutError:
                return None
            return verify_udp_datagram(reply, creds[name], expected_mode=UDPEnvelopeMode.ENCRYPTED_V2,
                                       expected_direction=RelayDirection.SERVER_TO_CLIENT).sequence
        epoch = os.urandom(16)
        for name, cred in creds.items():
            conns[name] = self.tcp(self.primary.port)
            conns[name].settimeout(3)
            conns[name].sendall(encode_tcp_preface(cred, RelayLane.PRIMARY) + encode_frame(b"\x10"))
            self.assertTrue(conns[name].recv(4096))
            socks[name] = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            socks[name].settimeout(1)
            self.addCleanup(socks[name].close)
            self.addCleanup(conns[name].close)
        first = [ask("otto", n) for n in (1, 2, 3)]
        self.assertEqual(first, sorted(set(first)))
        self.assertIsNotNone(ask("nora", 1))
        self.assertEqual(lanes.look_for_ended(), 0)
        self.store.reset_password("nora", "pw-new-12345")
        self.assertEqual(lanes.look_for_ended(), 1)
        self.assertEqual(conns["nora"].recv(4096), b"")
        self.assertIsNone(ask("nora", 2))
        conns["otto"].sendall(encode_frame(b"\x10"))
        self.assertTrue(conns["otto"].recv(4096))
        self.udp.close()                                      # the same launch and relay, a new server
        self.udp = UDPLane(self.store, "127.0.0.1", 0, self.log, echo_udp).start()
        self.assertGreater(ask("otto", 4), first[-1])

    def test_two_region_relays_in_one_launch(self):
        """The launcher's North America and Europe UDP relays use their own
        nonce epochs and sequence numbers; both work, each gets its replies
        in its own epoch, and pushes follow the relay used last."""
        cred = self.client.register("max", "pw-max-123456", "Max").credential
        target = ("127.0.0.1", self.udp.port)
        relays = []
        for _ in range(2):
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            sock.settimeout(5)
            relays.append((sock, os.urandom(16)))

        def send(i, seq, body):
            sock, epoch = relays[i]
            sock.sendto(encode_udp_datagram(cred, seq, RelayDirection.CLIENT_TO_SERVER, body,
                                            mode=UDPEnvelopeMode.ENCRYPTED_V2, nonce_epoch=epoch), target)

        def recv(i):
            sock, _epoch = relays[i]
            reply, _ = sock.recvfrom(65535)
            return verify_udp_datagram(reply, cred, expected_mode=UDPEnvelopeMode.ENCRYPTED_V2,
                                       expected_direction=RelayDirection.SERVER_TO_CLIENT)

        send(0, 1, b"na")
        env = recv(0)
        self.assertEqual((env.payload, env.nonce_epoch), (b"echo:na", relays[0][1]))
        send(1, 1, b"eu")                      # the other relay starts at sequence 1 too
        env = recv(1)
        self.assertEqual((env.payload, env.nonce_epoch), (b"echo:eu", relays[1][1]))
        self.assertEqual(len(self.events("udp_route")), 1)
        self.assertTrue(self.udp.push(cred.launch_id, b"pushed"))
        env = recv(1)                          # to the relay used last
        self.assertEqual((env.payload, env.nonce_epoch), (b"pushed", relays[1][1]))
        send(1, 1, b"eu")                      # a replay on that relay is still refused
        self.wait_for("udp_replay", 1)
        self.assertEqual(len(self.events("udp_datagram")), 2)
        for sock, _epoch in relays:
            sock.close()

    def test_replayed_tampered_and_v1_datagrams_are_dropped(self):
        cred = self.client.register("lee", "pw-lee-123456", "Lee").credential
        epoch = os.urandom(16)
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        target = ("127.0.0.1", self.udp.port)
        good = encode_udp_datagram(cred, 5, RelayDirection.CLIENT_TO_SERVER, b"a",
                                   mode=UDPEnvelopeMode.ENCRYPTED_V2, nonce_epoch=epoch)
        sock.sendto(good, target)
        self.wait_for("udp_datagram", 1)
        sock.sendto(good, target)                      # replay
        self.wait_for("udp_replay", 1)
        tampered = bytearray(encode_udp_datagram(cred, 6, RelayDirection.CLIENT_TO_SERVER, b"b",
                                                 mode=UDPEnvelopeMode.ENCRYPTED_V2, nonce_epoch=epoch))
        tampered[-1] ^= 1
        sock.sendto(bytes(tampered), target)
        old = bytearray(encode_udp_datagram(cred, 7, RelayDirection.CLIENT_TO_SERVER, b"c",
                                            mode=UDPEnvelopeMode.ENCRYPTED_V2, nonce_epoch=epoch))
        old[4] = 1                                     # says it is of the mode that wasn't encrypted
        sock.sendto(bytes(old), target)                # downgrade attempt
        self.wait_for("udp_rejected", 2)
        self.assertEqual(len(self.events("udp_datagram")), 1)


@unittest.skipUnless(PACKAGE.is_dir(), "player package not present")
class DevPackageTests(unittest.TestCase):
    def test_retargeted_copy_is_manifest_consistent_and_original_untouched(self):
        from sightline_dev.profile import build_endpoints, make_dev_package, verify_manifest
        import json
        self.assertEqual(verify_manifest(PACKAGE), [])
        with tempfile.TemporaryDirectory() as tmp:
            endpoints = build_endpoints(
                public_host="192.168.1.50", auth_port=30446, auth_pin="AB" * 32,
                primary_port=30443, channel_port=30444, udp_port=30445, lane_pin="CD" * 32)
            out = make_dev_package(PACKAGE, Path(tmp) / "dev", endpoints)
            self.assertEqual(verify_manifest(out), [])
            doc = json.loads((out / "client/ironsight-endpoints.json").read_text())
            profile = doc["profiles"]["Public"]
            self.assertEqual(profile["auth_host"], "192.168.1.50")
            ports = [profile["auth_port"], profile["information"]["primary_tcp_port"],
                     profile["information"]["channel_tcp_port"],
                     profile["regions"]["nae"]["gameplay_udp_port"]]
            self.assertEqual(len(set(ports)), 4)
            import hashlib
            digest = hashlib.sha256((out / "client/ironsight-endpoints.json").read_bytes()).hexdigest().upper()
            self.assertIn(digest, (out / "scripts/IronsightEndpointProfiles.psm1").read_text())
        self.assertEqual(verify_manifest(PACKAGE), [])  # original still pristine


if __name__ == "__main__":
    unittest.main(verbosity=2)
