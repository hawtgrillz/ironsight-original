# SPDX-License-Identifier: AGPL-3.0-only
"""ironsight_retail: the bytes that launchers and servers of different ages must agree on, and every way to be refused.
The hex strings are from before the library was written new; they must never change."""
import hashlib
import json
import socket
import ssl
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import ironsight_retail                                                                                   # noqa: E402
from ironsight_retail import auth_client as ac, auth_wire as aw, relay_identity as ri                     # noqa: E402
from ironsight_retail.protocol import Frame, FrameDecoder, encode_frame                                   # noqa: E402

H = bytes.fromhex
UP, DOWN = ri.RelayDirection.CLIENT_TO_SERVER, ri.RelayDirection.SERVER_TO_CLIENT
V2 = ri.UDPEnvelopeMode.ENCRYPTED_V2
ID, KEY, END, THEN = H("0102030405060708090a0b0c0d0e0f10"), bytes(range(0x64, 0x84)), 2000000000, 1900000000
NONCE, EPOCH = H("c9cacbcccdcecfd0d1d2d3d4d5d6d7d8"), H("2122232425262728292a2b2c2d2e2f30")
PREFACE = {
    ri.RelayLane.PRIMARY: H("534c545001010102030405060708090a0b0c0d0e0f1000000000713fb300c9cacbcccdcecfd0d1d2d3d4d5d6d7d8"
                            "37181850ca63bebedd3a313824fc6a70028164246a6d6fdcf26078570cd31f5f"),
    ri.RelayLane.CHANNEL: H("534c545001020102030405060708090a0b0c0d0e0f1000000000713fb300c9cacbcccdcecfd0d1d2d3d4d5d6d7d8"
                            "c2dbf1a1feda2cc035dbb60f78f4e9be56f0bc93ad4849c437b6d108ee06f147")}
PACKETS = [(UP, 1, b"hello match", H("534c554402010102030405060708090a0b0c0d0e0f102122232425262728292a2b2c2d2e2f30"
                                     "0000000000000001dcd7f6d35f8678f76ded13c8f5573898137ac3a2726f757e0f0f6a")),
           (DOWN, 7, b"hello match", H("534c554402020102030405060708090a0b0c0d0e0f102122232425262728292a2b2c2d2e2f30"
                                       "000000000000000770b1ae14e8498df4eaf3e274389a8418ef3d43e559879d01bdedfb")),
           (UP, 1, b"", H("534c554402010102030405060708090a0b0c0d0e0f102122232425262728292a2b2c2d2e2f30"
                          "0000000000000001c6e3150032aa43c64e79cf2ced49daaa"))]


def launch(**other):
    return ri.LaunchCredential(**{"launch_id": ID, "relay_key": KEY, "expires_at": END, **other})


def changed(data, at):
    return data[:at] + bytes([data[at] ^ 1]) + data[at + 1:]


class Messages(unittest.TestCase):
    def test_bytes(self):
        self.assertEqual(encode_frame(H("41010203")), H("00040041010203"))
        self.assertEqual(encode_frame(b"\x9e", flags=5), H("0501009e"))
        self.assertEqual(encode_frame(bytearray(b"\x9e")), H("0001009e"))
        self.assertEqual(len(encode_frame(bytes(8192))), 8195)
        for bad, flags in ((bytes(8193), 0), (b"", 0), (b"a", 256), (b"a", -1)):
            with self.assertRaises(ValueError):
                encode_frame(bad, flags=flags)
        self.assertIs(ironsight_retail.Frame, Frame)

    def test_pieces(self):
        d = FrameDecoder()
        self.assertEqual(d.feed(H("0004004101")), [])
        got = d.feed(H("02030501009e0001"))
        self.assertEqual(got, [Frame(0, H("41010203")), Frame(flags=5, payload=b"\x9e")])
        self.assertEqual([f.opcode for f in got], [65, 158])
        self.assertEqual(d.feed(H("007a")), [Frame(0, b"\x7a")])
        many = [Frame(n % 256, bytes([n % 251]) * (1 + n * 37 % 8192)) for n in range(60)]
        wire = b"".join(encode_frame(f.payload, flags=f.flags) for f in many)
        for size in (1, 2, 3, 700, 8195, len(wire)):
            d, got = FrameDecoder(), []
            for at in range(0, len(wire), size):
                got += d.feed(memoryview(wire)[at:at + size])
            self.assertEqual(got, many)

    def test_not_the_games_stream(self):
        for bad in ("000000", "000120"):
            with self.assertRaises(ValueError):
                FrameDecoder().feed(H(bad))

    def test_a_message_stays_as_it_is(self):
        f = Frame(0, b"a")
        with self.assertRaises(AttributeError):
            f.flags = 1
        self.assertIsNone(Frame(0, b"").opcode)
        self.assertIsInstance(f.payload, bytes)


class Launch(unittest.TestCase):
    def test_what_a_launch_is(self):
        c = launch()
        self.assertEqual(c, launch())
        for text in (repr(c), str(c)):
            self.assertFalse(KEY.hex() in text or repr(KEY)[2:-1] in text)
        with self.assertRaises(AttributeError):
            c.expires_at = 5
        for bad in ({"launch_id": bytes(16)}, {"launch_id": ID[1:]}, {"launch_id": ID.hex()}, {"relay_key": bytes(32)},
                    {"relay_key": KEY + b"a"}, {"expires_at": 0}, {"expires_at": 1.5}, {"expires_at": True}, {"schema_version": 2}):
            with self.assertRaises(ri.LaunchCredentialError):
                launch(**bad)

    def test_names(self):
        self.assertTrue(issubclass(ri.LaunchCredentialError, ri.RelayIdentityError))
        self.assertTrue(issubclass(ri.LaunchAuthenticationError, ri.RelayIdentityError))
        self.assertTrue(issubclass(ri.RelayIdentityError, ValueError))
        self.assertEqual((ri.RelayLane.PRIMARY, ri.RelayLane.CHANNEL, UP, DOWN, V2, ri.TCP_PREFACE_SIZE), (1, 2, 1, 2, 2, 78))
        self.assertEqual(ri.RelayLane.CHANNEL.wire_name, "channel")

    def test_the_launchers_file(self):
        good = {"schema_version": 1, "launch_id": ID.hex(), "relay_key": KEY.hex(), "expires_at": END}
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, "launch.json")
            path.write_text(json.dumps(good))
            self.assertEqual(ri.load_launch_credential(path, now=THEN), launch())
            self.assertEqual(ri.load_launch_credential(path, now=END, require_unexpired=False), launch())
            with self.assertRaises(ri.LaunchCredentialError):
                ri.load_launch_credential(path, now=END)
            text = json.dumps(good)
            for bad in (text[:-1], "[]", "5", text[:-1] + ', "more": 1}', text[:-1] + f', "expires_at": {END}}}', text.replace(KEY.hex(), KEY.hex().upper()),
                        text + " " * 4096, "[" * 3000, json.dumps({**good, "schema_version": True}), json.dumps({**good, "expires_at": str(END)})):
                path.write_text(bad)
                with self.assertRaises(ri.LaunchCredentialError) as caught:
                    ri.load_launch_credential(path, now=THEN)
                self.assertNotIn(KEY.hex()[:20], str(caught.exception).lower())
            path.write_text(text)
            Path(folder, "link").symlink_to(path)
            for bad in (Path(folder, "link"), Path(folder), Path(folder, "none")):
                with self.assertRaises(ri.LaunchCredentialError):
                    ri.load_launch_credential(bad, now=THEN)

    def test_lanes_by_name(self):
        for lane in ri.RelayLane:
            self.assertIs(ri.RelayLane.from_name(lane.wire_name), lane)
        for bad in ("", "PRIMARY", "lobby", None):
            with self.assertRaises(ValueError):
                ri.RelayLane.from_name(bad)


class Connections(unittest.TestCase):
    def test_bytes(self):
        for lane, wire in PREFACE.items():
            self.assertEqual(ri.encode_tcp_preface(launch(), lane, timestamp=THEN, nonce=NONCE), wire)
            for got in (ri.parse_tcp_preface(wire), ri.verify_tcp_preface(wire, launch(), expected_lane=lane, now=THEN)):
                self.assertEqual((got.launch_id, got.timestamp, got.nonce), (ID, THEN, NONCE))
                self.assertIs(got.lane, lane)

    def test_with_the_clock(self):
        a, b = (ri.encode_tcp_preface(launch(expires_at=int(time.time()) + 60), ri.RelayLane.PRIMARY) for _ in "ab")
        self.assertNotEqual(ri.parse_tcp_preface(a).nonce, ri.parse_tcp_preface(b).nonce)
        ri.verify_tcp_preface(a, launch(expires_at=int(time.time()) + 60))
        with self.assertRaises(ri.LaunchCredentialError):
            ri.encode_tcp_preface(launch(expires_at=5), ri.RelayLane.PRIMARY)

    def test_time(self):
        wire = PREFACE[ri.RelayLane.PRIMARY]
        for now in (THEN + 30, THEN - 30, THEN + 30.9):
            ri.verify_tcp_preface(wire, launch(), now=now)
        ri.verify_tcp_preface(wire, launch(), now=THEN + 3600, max_clock_skew=3600)
        for now in (THEN + 31, THEN - 31):
            with self.assertRaises(ri.LaunchAuthenticationError):
                ri.verify_tcp_preface(wire, launch(), now=now)
        with self.assertRaises(ri.LaunchCredentialError):
            ri.verify_tcp_preface(wire, launch(), now=END)
        with self.assertRaises(ri.LaunchAuthenticationError):                    # made after the launch's end
            ri.verify_tcp_preface(wire, launch(expires_at=THEN - 5), now=THEN - 10)
        for skew in (3601, -1, 1.5):
            with self.assertRaises(ValueError):
                ri.verify_tcp_preface(wire, launch(), now=THEN, max_clock_skew=skew)

    def test_refused(self):
        wire = PREFACE[ri.RelayLane.PRIMARY]
        for bad in (changed(wire, 77), wire[:77], wire + b"a", b"", changed(wire, 0), wire[:4] + b"\2" + wire[5:],
                    wire[:5] + b"\x09" + wire[6:], wire[:6] + bytes(16) + wire[22:], wire[:22] + bytes(8) + wire[30:],
                    wire[:30] + bytes(16) + wire[46:], changed(wire, 25), changed(wire, 40), changed(wire, 10)):
            with self.assertRaises(ri.LaunchAuthenticationError):
                ri.verify_tcp_preface(bad, launch(), now=THEN)
        for other in ({"launch_id": KEY[:16]}, {"relay_key": KEY[::-1]}):
            with self.assertRaises(ri.LaunchAuthenticationError):
                ri.verify_tcp_preface(wire, launch(**other), now=THEN)
        with self.assertRaises(ri.LaunchAuthenticationError):
            ri.verify_tcp_preface(wire, launch(), expected_lane=ri.RelayLane.CHANNEL, now=THEN)


class Packets(unittest.TestCase):
    def test_each_number_once(self):
        w = ri.SequenceReplayWindow()
        steps = ((5, 1), (5, 0), (3, 1), (3, 0), (70, 1), (6, 0), (7, 1), (7, 0), (200, 1), (136, 0), (137, 1), (200, 0))
        self.assertEqual([w.accept(n) for n, _ in steps], [bool(new) for _, new in steps])
        self.assertTrue(w.accept((1 << 64) - 1))
        for bad in (0, -1):
            with self.assertRaises(ValueError):
                w.accept(bad)

    def test_the_window_against_a_list_of_all(self):
        import random
        rnd, w, seen, top = random.Random(4), ri.SequenceReplayWindow(), set(), 0
        for _ in range(20000):
            n = max(1, top + rnd.randint(-80, 9) + (200 if rnd.random() < .002 else 0))
            new = n not in seen and n > top - 64
            self.assertEqual(w.accept(n), new)
            seen.add(n)
            top = max(top, n)

    def test_bytes(self):
        for way, n, plain, wire in PACKETS:
            for keys in (None, ri.build_udp_aead_context(launch(expires_at=int(time.time()) + 60), way)):
                self.assertEqual(ri.encode_udp_datagram(launch(), n, way, plain, mode=V2, nonce_epoch=EPOCH, aead_context=keys, now=THEN), wire)
                got = ri.verify_udp_datagram(wire, launch(), expected_mode=V2, expected_direction=way, aead_context=keys, now=THEN)
                self.assertEqual((got.mode, got.direction, got.launch_id, got.sequence, got.nonce_epoch, got.payload), (V2, way, ID, n, EPOCH, plain))
            self.assertEqual(ri.parse_udp_datagram(wire, expected_mode=V2).payload, wire[46:])
            self.assertEqual(len(wire), len(plain) + 62)

    def test_refused(self):
        way, n, plain, wire = PACKETS[0]
        verify = lambda data, c=None, **k: ri.verify_udp_datagram(data, c or launch(), expected_mode=V2, now=THEN, **k)
        for bad in [changed(wire, at) for at in range(len(wire))] + [wire[:61], b"", wire + b"a", wire + bytes(65536),
                                                                     wire[:38] + bytes(8) + wire[46:], wire[:6] + bytes(16) + wire[22:]]:
            with self.assertRaises(ri.LaunchAuthenticationError):
                verify(bad)
        for other in ({"launch_id": KEY[:16]}, {"relay_key": KEY[::-1]}):
            with self.assertRaises(ri.LaunchAuthenticationError):
                verify(wire, launch(**other))
        keys = ri.build_udp_aead_context(launch(expires_at=int(time.time()) + 60), DOWN)
        for more in ({"expected_direction": DOWN}, {"aead_context": keys}):
            with self.assertRaises(ri.LaunchAuthenticationError):
                verify(wire, **more)
        for call in (lambda: ri.verify_udp_datagram(wire, launch(), expected_mode=V2, now=END),
                     lambda: ri.encode_udp_datagram(launch(), 1, UP, b"", mode=V2, nonce_epoch=EPOCH, now=END),
                     lambda: ri.build_udp_aead_context(launch(expires_at=5), UP)):
            with self.assertRaises(ri.LaunchCredentialError):
                call()
        self.assertNotIn(KEY.hex(), repr(keys))

    def test_wrong_use(self):
        send = lambda n=1, body=b"", epoch=EPOCH, c=None, **k: ri.encode_udp_datagram(c or launch(), n, UP, body, mode=V2, nonce_epoch=epoch, now=THEN, **k)
        self.assertEqual(len(send(body=bytes(65473))), 65535)
        soon = int(time.time()) + 60
        down, other = ri.build_udp_aead_context(launch(expires_at=soon), DOWN), ri.build_udp_aead_context(launch(launch_id=KEY[:16], expires_at=soon), UP)
        for more in ({"n": 0}, {"body": bytes(65474)}, {"epoch": EPOCH[1:]}, {"epoch": None}, {"aead_context": down}, {"aead_context": other}):
            with self.assertRaises(ValueError):
                send(**more)


class Accounts(unittest.TestCase):
    ZOE = {"schema_version": 1, "account_id": 7, "player_id": 8, "profile_id": 9, "handle": "Zoe", "wallet": {"gp": 10}}

    def test_what_a_player_may_know(self):
        wallet = {"gp": 10}
        a = aw.PlayerAccountSnapshot(7, 8, 9, "Zoe", wallet)
        wallet["gp"] = 0
        self.assertEqual(a.to_public_dict(), self.ZOE)
        self.assertIs(type(a.to_public_dict()["wallet"]), dict)
        json.dumps(a.to_public_dict())
        like = SimpleNamespace(account_id=7, player_id=8, profile_id=9, handle="Zoe", wallet={"gp": 10}, password="secret")
        self.assertEqual(aw.PlayerAccountSnapshot.from_account(like), a)
        self.assertEqual(aw.PlayerAccountSnapshot.from_public_dict(self.ZOE), a)
        with self.assertRaises(AttributeError):
            a.handle = "Max"
        with self.assertRaises(TypeError):
            a.wallet["gp"] = 5

    def test_refused(self):
        for bad in ((-1, 8, 9, "Zoe", {}), (1 << 32, 8, 9, "Zoe", {}), (7, True, 9, "Zoe", {}), (7, 8, 9, "", {}), (7, 8, 9, "Z\noe", {}),
                    (7, 8, 9, "Z\0", {}), (7, 8, 9, "Z" * 65, {}), (7, 8, 9, 5, {}), (7, 8, 9, "Zoe", {"gp": -1}), (7, 8, 9, "Zoe", {"gp": 1 << 64}),
                    (7, 8, 9, "Zoe", {"": 1}), (7, 8, 9, "Zoe", {"g" * 65: 1}), (7, 8, 9, "Zoe", ["gp"])):
            with self.assertRaises(ValueError):
                aw.PlayerAccountSnapshot(*bad)

    def test_the_launch(self):
        d = aw.credential_to_dict(launch())
        self.assertEqual(d, {"schema_version": 1, "launch_id": ID.hex(), "relay_key": KEY.hex(), "expires_at": END})
        self.assertEqual(aw.credential_from_dict(d), launch())
        for bad in (None, {**d, "schema_version": 2}, {**d, "launch_id": ID.hex().upper()}, {**d, "relay_key": KEY.hex()[2:]},
                    {**d, "expires_at": "5"}, {k: v for k, v in d.items() if k != "relay_key"}):
            with self.assertRaises(ValueError):
                aw.credential_from_dict(bad)


class SigningIn(unittest.TestCase):
    """Against a small server of our own that gives one answer and keeps what it was asked."""

    @classmethod
    def setUpClass(cls):
        from datetime import datetime, timedelta, timezone
        from cryptography import x509
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import ec
        key, name = ec.generate_private_key(ec.SECP256R1()), x509.Name([x509.NameAttribute(x509.oid.NameOID.COMMON_NAME, "test")])
        now = datetime.now(timezone.utc)
        cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key()).serial_number(1)
                .not_valid_before(now - timedelta(days=1)).not_valid_after(now + timedelta(days=1)).sign(key, hashes.SHA256()))
        cls.folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.folder.cleanup)
        pem = Path(cls.folder.name, "both.pem")
        pem.write_bytes(cert.public_bytes(serialization.Encoding.PEM) + key.private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
        cls.context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        cls.context.load_cert_chain(pem)
        cls.pin = hashlib.sha256(cert.public_bytes(serialization.Encoding.DER)).hexdigest()

    def server(self, answer, wait=0.0):
        listener, asked = socket.create_server(("127.0.0.1", 0)), []
        self.addCleanup(listener.close)

        def run():
            try:
                conn, _ = listener.accept()
                with self.context.wrap_socket(conn, server_side=True) as tls:
                    tls.settimeout(5)
                    data = b""
                    while not data.endswith(b"\n"):
                        more = tls.recv(9000)
                        if not more:
                            return
                        data += more
                        asked.append(data)
                    time.sleep(wait)
                    tls.sendall(answer)
            except OSError:
                pass
        thread = threading.Thread(target=run, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 6)
        return listener.getsockname()[1], asked, thread

    def ask(self, answer, pin=None, wait=0.0, timeout=5.0):
        port, asked, thread = self.server(answer if isinstance(answer, bytes) else json.dumps(answer).encode() + b"\n", wait)
        try:
            return ac.AuthClient("127.0.0.1", port, pin or self.pin, timeout=timeout).login("zoe", "p\u00e4ss word"), asked
        finally:
            thread.join(6)
            self.asked = asked

    GOOD = {"ok": True, "profile": Accounts.ZOE, "credential": aw.credential_to_dict(launch()), "news": 5}

    def test_signed_in(self):
        for pin in (self.pin, self.pin.upper(), H(self.pin)):
            got, asked = self.ask(self.GOOD, pin)
            self.assertEqual((got.profile.handle, got.credential), ("Zoe", launch()))
            self.assertNotIn(KEY.hex(), repr(got))
            self.assertEqual(json.loads(asked[-1]), {"action": "login", "username": "zoe", "password": "p\u00e4ss word"})
        port, asked, _ = self.server(json.dumps(self.GOOD).encode() + b"\n")
        ac.AuthClient("127.0.0.1", port, self.pin).register("zoe", "pass", "Zoe")
        self.assertEqual(json.loads(asked[-1]), {"action": "register", "username": "zoe", "password": "pass", "handle": "Zoe"})
        port, asked, _ = self.server(json.dumps(self.GOOD).encode() + b"\n")
        ac.AuthClient("127.0.0.1", port, self.pin, own_keys=True).login("zoe", "pass")
        self.assertEqual(json.loads(asked[-1]), {"action": "login", "username": "zoe", "password": "pass", "own_keys": True})

    def test_another_certificate_hears_nothing(self):
        with self.assertRaises(ac.AuthClientError):
            self.ask(self.GOOD, "ab" * 32)
        self.assertEqual(self.asked, [])

    def test_bad_answers(self):
        good = self.GOOD
        for answer in ({"ok": False}, {"ok": False, "error": "too_many_attempts", "retry_after": 30}, {**good, "ok": 1}, {"ok": True},
                       {**good, "profile": {**good["profile"], "wallet": 5}}, {**good, "credential": {**good["credential"], "relay_key": "00" * 32}},
                       b"", b"hello\n", b"[]\n", b"\xff\n", json.dumps(good).encode(), b"[" * 8000 + b"\n", b" " * 9000 + b"\n"):
            with self.assertRaises(ac.AuthClientError) as caught:
                self.ask(answer)
            self.assertFalse("word" in str(caught.exception) or KEY.hex() in str(caught.exception))

    def test_no_server(self):
        with self.assertRaises(ac.AuthClientError):
            self.ask(self.GOOD, wait=1.0, timeout=0.3)
        with socket.create_server(("127.0.0.1", 0)) as s:
            port = s.getsockname()[1]
        with self.assertRaises(ac.AuthClientError):
            ac.AuthClient("127.0.0.1", port, self.pin).login("zoe", "pass")

    def test_checked_before_connecting(self):
        for bad in (("", 1, self.pin), ("a\n", 1, self.pin), ("a", 0, self.pin), ("a", 65536, self.pin), ("a", "1", self.pin), ("a", 1, "ab"), ("a", 1, b"ab"), ("a", 1, None)):
            with self.assertRaises(ValueError):
                ac.AuthClient(*bad)
        client = ac.AuthClient("127.0.0.1", 9, self.pin)
        for name, word in (("", "a"), ("a", ""), ("a\r", "a"), ("a", "a\0"), ("a" * 65, "a"), ("a", "a" * 1025), ("a", "\u20ac" * 342), ("a", "\ud800"), (5, "a"), ("a", None)):
            with self.assertRaises(ValueError) as caught:
                client.login(name, word)
            self.assertNotIsInstance(caught.exception, UnicodeError)       # (that one carries the text with it)
        with self.assertRaises(ValueError):
            client.register("a", "a", "b" * 65)


if __name__ == "__main__":
    unittest.main()
