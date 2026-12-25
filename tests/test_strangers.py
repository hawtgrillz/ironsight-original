# SPDX-License-Identifier: AGPL-3.0-only
"""Somebody without an account: what sign-up, the first bytes of a connection and a restart must not give them."""
import hashlib
import os
import socket
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from ironsight_retail.relay_identity import LaunchCredential, RelayDirection   # noqa: E402
from sightline_dev import auth_server, lanes, login_flow, snd   # noqa: E402
from sightline_dev.eventlog import EventLog   # noqa: E402
from sightline_dev import store as store_module   # noqa: E402
from sightline_dev.store import AccountError, AccountStore   # noqa: E402

PEER = ("203.0.113.7", 5)


class SignUp(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = os.path.join(folder.name, "a.sqlite3")
        self.store = AccountStore(self.path)
        self.addCleanup(self.store.close)
        self.auth = auth_server.AuthServer.__new__(auth_server.AuthServer)
        self.auth._store, self.auth._log = self.store, EventLog(None)
        self.auth._limits, self.auth._registration_open = auth_server.Limits(), True
        self.settings = {"self_hosted": True, "admins": ["BossMan"]}
        for p in (mock.patch.object(login_flow, "match_settings", lambda: self.settings),
                  mock.patch.dict(login_flow._KEEP, {"store": self.store})):
            p.start()
            self.addCleanup(p.stop)

    def ask(self, name, handle):
        import json
        line = json.dumps({"action": "register", "username": name, "password": "password1", "handle": handle})
        return self.auth._process(line.encode(), PEER) or b""

    def test_many_at_once_make_no_more_than_the_limit(self):
        got = []
        threads = [threading.Thread(target=lambda i=i: got.append(self.ask(f"name{i}", f"name{i}"))) for i in range(15)]
        [t.start() for t in threads]
        [t.join() for t in threads]
        self.assertEqual(sum(b'"ok":true' in g for g in got), auth_server.IP_REGISTERS)

    def test_refused_ones_count_too_but_not_as_accounts(self):
        self.assertIn(b'"ok":true', self.ask("taken", "taken"))
        with mock.patch.object(auth_server, "IP_REGISTER_TRIES", 8):
            for _ in range(7):
                self.assertEqual(self.ask("taken", "other"), b"")
            self.assertIn(b"too_many_attempts", self.ask("taken", "other"))
        self.assertIn(b'"ok":true', self.ask("second", "second"))

    def test_an_admins_name_is_not_given_out(self):
        for handle in ("BossMan", "bossman", "Boss Man", "BossMan!", "Server", "SYSTEM", "TheAdmin", "Mod"):
            self.assertIn(b"handle_invalid", self.ask("x" + str(len(handle)), handle))
        old = self.store.register("before", "password1", "Boss Man")         # an account made before this check
        self.assertEqual(login_flow.launcher_safe_handle(self.store, old.account_id, "Boss Man"), f"Player{old.account_id}")
        self.assertEqual(login_flow.launcher_safe_handle(self.store, old.account_id, "*Ser ver*"), f"Player{old.account_id}")
        self.assertEqual(login_flow.launcher_safe_handle(self.store, old.account_id, "*-Bandai-*"), "-Bandai-")

    def test_invisible_and_control_characters(self):
        for i, handle in enumerate(("Boss\u200bMan", "Boss\x1b[31mMan", "B\u043essMan")):
            self.assertIn(b"handle_invalid", self.ask(f"inv{i}", handle))
        for name, handle in (("red\x1b[31m", "Red"), ("redder", "Red\u202e")):
            with self.assertRaises(AccountError):
                self.store.register(name, "password1", handle)
        old = self.store.register("oldone", "password1", "Old")       # made before: goes on, shown without its effects
        self.store._db.execute("UPDATE accounts SET username = ?, handle = ? WHERE id = ?", ("o\x1b[31m", "Boss\u200bMan", old.account_id))
        self.store._db.commit()
        self.assertIsNotNone(self.store.login("o\x1b[31m", "password1"))
        self.assertEqual(login_flow.launcher_safe_handle(self.store, old.account_id, "Boss\u200bMan"), f"Player{old.account_id}")

    def test_no_new_accounts(self):
        self.settings["new_accounts"] = False
        self.assertIn(b"registration_closed", self.ask("friend", "friend"))

    def test_half_a_character_leaves_no_transaction_open(self):
        with self.assertRaises(AccountError):
            self.store.register("abc\ud800", "password1", "abc")
        self.assertFalse(self.store._db.in_transaction)

    def test_a_stale_view_of_the_file_heals(self):
        account = self.store.register("owner", "password1", "owner")
        self.store._db.execute("BEGIN")
        self.store._db.execute("SELECT * FROM accounts").fetchall()
        other = AccountStore(self.path)
        other.reset_password("owner", "password2")
        other.close()
        self.assertTrue(self.store.issue_credential(account.account_id).relay_key)


    def test_discord_sign_ups_are_counted_first_too(self):
        made = []

        def hook(_store, request, registration_open=True):
            time.sleep(0.05)
            if request["handle"].startswith("no"):
                return None, {"ok": False, "error": "handle_taken"}
            made.append(request["handle"])
            return self.store.register("d" + request["handle"], "password1", request["handle"]), {"created": True}
        self.auth._limits = auth_server.Limits()

        def ask(handle):
            return self.auth._process(b'{"action":"discord","discord_token":"t","handle":"%s"}' % handle.encode(), PEER) or b""
        with mock.patch.object(auth_server, "_flow_hook", lambda name: hook if name == "auth_discord" else None):
            for i in range(7):                                       # refused ones aren't accounts
                self.assertIn(b"handle_taken", ask(f"no{i}"))
            threads = [threading.Thread(target=ask, args=(f"yes{i}",)) for i in range(15)]
            [t.start() for t in threads]
            [t.join() for t in threads]
        self.assertEqual(len(made), auth_server.IP_REGISTERS)


class Passwords(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = os.path.join(folder.name, "a.sqlite3")
        self.store = AccountStore(self.path)
        self.addCleanup(self.store.close)

    def salt(self, name):
        return self.store._db.execute("SELECT salt FROM accounts WHERE username = ?", (name,)).fetchone()[0]

    def old_hash(self, name, password):
        """As an older copy of the server writes it."""
        salt = os.urandom(16)
        self.store._db.execute("UPDATE accounts SET salt = ?, pw_hash = ? WHERE username = ?",
                               (salt, hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 200_000), name))
        self.store._db.commit()

    def test_new_ones_take_600000_rounds_and_old_ones_go_on(self):
        self.store.register("new", "password1", "new")
        self.store.register("old", "password1", "old")
        self.assertEqual(int.from_bytes(self.salt("new")[:4], "big"), 600_000)
        self.old_hash("old", "password2")
        for name, right, wrong in (("new", "password1", "password2"), ("old", "password2", "password1")):
            self.assertIsNotNone(self.store.login(name, right))
            self.assertIsNone(self.store.login(name, wrong))
        self.assertEqual(len(self.salt("old")), 16)                   # a sign-in changes nothing
        self.store.reset_password("old", "password3")
        self.assertEqual(int.from_bytes(self.salt("old")[:4], "big"), 600_000)
        self.assertIsNotNone(self.store.login("old", "password3"))
        self.assertIsNone(self.store.login("old", "password2"))

    def test_every_answer_is_the_same_work(self):
        self.store.register("new", "password1", "new")
        self.store.register("old", "password1", "old")
        self.old_hash("old", "password1")
        real, rounds = hashlib.pbkdf2_hmac, []

        def count(name, password, salt, n):
            rounds[-1] += n
            return real(name, password, salt, 1)
        with mock.patch.object(store_module.hashlib, "pbkdf2_hmac", count):
            for name in ("new", "old", "nobody"):
                rounds.append(0)
                self.store.login(name, "password1")
        self.assertEqual(rounds, [600_000] * 3)

    def test_a_new_password_cuts_who_is_in_the_game(self):
        cut = []

        class Conn:
            def __init__(self, name):
                self.name = name

            def shutdown(self, _how):
                cut.append(self.name)
        ids = {n: self.store.register(n, "password1", n).account_id for n in ("one", "two")}
        with mock.patch.object(lanes, "_OPEN", {}), mock.patch.object(lanes, "_open_thread", object()):
            creds = {n: self.store.issue_credential(i) for n, i in ids.items()}
            for n, c in creds.items():
                lanes._launch_open(self.store, c.launch_id, Conn(n), EventLog(None))
            self.assertEqual((lanes.look_for_ended(), cut), (0, []))
            other = AccountStore(self.path)                           # run_server.py reset-password, beside the server
            other.reset_password("one", "password2")
            other.close()
            self.assertEqual((lanes.look_for_ended(), cut), (1, ["one"]))
            for conn in list(lanes._OPEN[(self.store, creds["one"].launch_id)][1]):
                lanes._launch_closed(self.store, creds["one"].launch_id, conn)
            self.assertNotIn((self.store, creds["one"].launch_id), lanes._OPEN)
            # one that only grew old is left alone, although a sign-in clears its row away
            late = creds["two"].expires_at + 5
            with mock.patch.object(store_module.time, "time", lambda: late):
                self.store.issue_credential(ids["one"])
                self.assertIsNone(self.store.lookup_launch(creds["two"].launch_id))
                self.assertEqual(lanes.look_for_ended(), 0)
            # and so is everybody when the file can't be read
            with mock.patch.object(self.store, "launch_ended", side_effect=OSError):
                self.assertEqual(lanes.look_for_ended(), 0)
        self.assertEqual(cut, ["one"])


class Connections(unittest.TestCase):
    def test_a_dripping_connection_is_given_up(self):
        a, b = socket.socketpair()
        with a, b:
            a.sendall(b"S")
            threading.Timer(0.3, a.sendall, (b"S",)).start()
            with self.assertRaises(EOFError):
                lanes._read_exact(b, 78, seconds=0.2)

    def test_packet_numbers_go_on_after_a_restart(self):
        cred = LaunchCredential(os.urandom(16), os.urandom(32), int(time.time()) + 60)
        def state():
            keys = [lanes.build_udp_aead_context(cred, way) for way in RelayDirection]
            return lanes._UDPState(cred, 1, *keys)
        first = state().next_sequence
        time.sleep(0.02)
        self.assertGreater(state().next_sequence, first)

    def test_the_notes_file_has_an_end(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(snd, "NOTE_MAX", 100):
            path = os.path.join(folder, "notes.log")
            for _ in range(200):
                snd.append(path, "x" * 30 + "\n")
            self.assertEqual(sorted(os.listdir(folder)), ["notes.log", "notes.log.old"])
            self.assertLess(os.path.getsize(path), 200)


if __name__ == "__main__":
    unittest.main()
