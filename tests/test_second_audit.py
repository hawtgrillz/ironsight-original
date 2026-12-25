# SPDX-License-Identifier: AGPL-3.0-only
"""The second security round (Dec 24): floats that are no numbers, made-up objects, many sign-ins, the door of a room's match."""
import os
import struct
import sys
import time
import types
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from ironsight_retail.protocol import Frame  # noqa: E402
from sightline_dev import auth_server, bots, login_flow as lf  # noqa: E402

NAN = struct.pack("<f", float("nan"))
ME = 0x401


def e(n):
    return struct.pack("<I", n)


class Floats(unittest.TestCase):
    def test_no_number_becomes_0(self):
        for op, at in lf.FLOATS_AT.items():
            good = bytes([op]) + bytes(range(1, 60)) + bytes(80)
            for o in at:
                for bad in (NAN, struct.pack("<f", float("-inf")), struct.pack("<f", 3e38)):
                    msg = good[:o] + bad + good[o + 4:]
                    self.assertEqual(lf._clean_floats(msg), good[:o] + bytes(4) + good[o + 4:])

    def test_a_real_one_is_not_touched(self):
        a2 = bytes.fromhex("a215060000a316da444130f8417c4750c53b3f2ec13cff31430000000062cdfbbcfba145be46107bbf00")
        fa = bytes.fromhex("faa2070000a9122dc434e798419dcd4bc33146b5c2fa6f0c3c265345bf00") + bytes(67)
        for msg in (a2, fa, b"\x90" + bytes(4), b"\xf3" + NAN, b""):
            self.assertIs(lf._clean_floats(msg), msg)
        self.assertIn(len(a2), lf.PLAYER_MSG_BYTES[0xA2])

    def test_movement(self):
        state = b"\x84\x01\x02" + e(ME) + b"\x10" + e(1) + NAN + struct.pack("<3h", 10, 20, 30) + bytes(10)
        chars, _objs = lf.split_states(state)
        self.assertEqual(struct.unpack_from("<f", chars[0][1], 11)[0], 0.0)
        self.assertEqual(lf._entry_pos(chars[0][1]), (10, 20, 30))


class BombMessages(unittest.TestCase):
    def test_only_the_games_own_names_and_sizes(self):
        snd = lf.snd
        me = types.SimpleNamespace(account_id=7001, entity=ME)

        def why(name, body):
            raw = name.encode()
            return snd.trigger_refused(me, 1, b"\x98" + bytes([len(raw)]) + raw + e(7001) + body, now=100.0)
        body = snd.PLANT_FINISH_BODIES["a"][4:]
        with mock.patch.dict(snd.S, {"phase": "live", "planted_at": 90.0, "carrier": None}, clear=True), \
                mock.patch.object(snd, "active", lambda: True), mock.patch.object(snd, "attack_team", lambda: 0), \
                mock.patch.object(snd, "_near_places", lambda: {}):
            for name in ("check_start_defuse_bomb_a", "check_cancel_defuse_bomb_b", "leave_defuse_bomb_a", "check_defuse_bomb_b"):
                self.assertEqual(why(name, body), "")
                self.assertEqual(why(name + "Z" * 200, body), "no such site")
                self.assertEqual(why(name, body + bytes(5000)), "too long")
            snd.S["planted_at"] = None
            self.assertEqual(why("leave_install_dem_a", body), "")
            self.assertEqual(why("leave_install_dem_" + "Z" * 200, body), "no such site")


class MadeUpObjects(unittest.TestCase):
    def test_the_table_has_an_end_and_is_not_searched_each_time(self):
        class Table(dict):
            looked = 0

            def items(self):
                Table.looked += 1
                return super().items()
        with mock.patch.object(bots, "_REPORTED", Table()), mock.patch.dict(bots._STATE, {"reported_look": 0.0}):
            for n in range(20000):
                bots.note_reported(n)
            self.assertLessEqual(len(bots._REPORTED), bots.REPORTED_MOST + 1)
            self.assertLessEqual(Table.looked, 3)
            bots.note_reported(5)                                   # one that is known goes on


class Limits(unittest.TestCase):
    def test_many_sign_ins_of_one_account_count_as_one(self):
        with mock.patch.object(lf, "_limits_on", lambda: True), mock.patch.dict(lf._RATES, clear=True), \
                mock.patch.object(lf, "_msg_refused", lambda *a: None):
            went = sum(not lf._tcp_too_often(types.SimpleNamespace(launch_id=bytes([n % 20]) * 16, account_id=7), b"\x30") for n in range(200))
            other = lf._tcp_too_often(types.SimpleNamespace(launch_id=b"z" * 16, account_id=8), b"\x30")
        self.assertLess(went, 25)
        self.assertFalse(other)

    def test_launcher_rounds_count_as_throws(self):
        s = types.SimpleNamespace(launch_id=b"q" * 16, account_id=7)
        with mock.patch.object(lf, "_limits_on", lambda: True), mock.patch.dict(lf._RATES, clear=True), \
                mock.patch.object(lf, "_msg_refused", lambda *a: None):
            went = sum(not lf._udp_too_often(s, b"\x96" + e(ME) + bytes(60)) for _ in range(200))
        self.assertLess(went, 50)

    def test_right_sign_ins_have_a_limit_too(self):
        auth = auth_server.AuthServer.__new__(auth_server.AuthServer)
        auth._limits, auth._registration_open = auth_server.Limits(), True
        auth._log = types.SimpleNamespace(write=lambda *a, **kw: None)
        account = types.SimpleNamespace(account_id=1)
        auth._store = types.SimpleNamespace(login=lambda u, p: account)
        refuse = {"ok": False, "error": "second"}
        with mock.patch.object(auth_server, "_flow_hook", lambda name: (lambda *a: refuse) if name == "auth_password_check" else None):
            line = b'{"action":"login","username":"abc","password":"password1"}'
            got = [auth._process(line, ("203.0.113.7", 1)) for _ in range(auth_server.IP_SIGN_INS + 1)]
            self.assertNotIn(b"too_many", b"".join(got[:-1]))
            self.assertIn(b"too_many", got[-1])
            self.assertNotIn(b"too_many", auth._process(line, ("203.0.113.8", 1)))


class Door(unittest.TestCase):
    def setUp(self):
        now = time.monotonic()
        self.room = {"id": 5, "status": lf.custom_rooms.STATUS_PLAYING, "members": {1: {}, 3: {}}}
        self.players = {bytes([n]) * 16: types.SimpleNamespace(launch_id=bytes([n]) * 16, account_id=n) for n in (1, 3, 9)}
        for p in (mock.patch.object(lf, "match_settings", lambda: {}), mock.patch.object(lf, "rooms_on", lambda: True),
                  mock.patch.object(lf, "_match_over", lambda: False), mock.patch.object(lf, "_log_event", lambda *a, **kw: None),
                  mock.patch.object(lf.custom_rooms, "get", lambda rid: self.room if rid == 5 else None),
                  mock.patch.object(lf.matchstate, "MATCH", lf.matchstate.Match(players=self.players)),
                  mock.patch.dict(lf._ROOM_MATCH, {"room": 5, "members": [1], "at": now - 300.0}, clear=True),
                  mock.patch.dict(lf._COMING, clear=True),
                  mock.patch.dict(lf._entered_at, {bytes([1]) * 16: now - 290.0, bytes([3]) * 16: now - 100.0, bytes([9]) * 16: now - 900.0},
                                  clear=True)):
            p.start()
            self.addCleanup(p.stop)

    def may(self, n):
        return lf._may_enter(types.SimpleNamespace(launch_id=bytes([n]) * 16, account_id=n))

    def test_the_last_matchs_results_are_no_way_in(self):
        self.assertTrue(self.may(1))
        self.assertFalse(self.may(9))

    def test_still_closed_when_those_it_began_with_have_left(self):
        del self.players[bytes([1]) * 16], self.players[bytes([9]) * 16]
        self.assertTrue(self.may(3))
        self.assertFalse(self.may(9))


if __name__ == "__main__":
    unittest.main()
