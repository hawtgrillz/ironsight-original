# SPDX-License-Identifier: AGPL-3.0-only
"""Custom rooms others can join (custom_rooms.py, login_flow room_*): the
room list, joining (password, full, party-only), teams and Ready, the room
master's Start taking everyone along, leaving. Off unless match_settings
"custom_rooms": true."""

from pathlib import Path
import struct
import time
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from sightline_dev import custom_rooms as cr  # noqa: E402
from sightline_dev import login_flow as lf  # noqa: E402
from sightline_dev import parties  # noqa: E402

from test_custom_room import CREATE_TDM  # noqa: E402  (Rust, 12 players, score 100, Everyone)

A, B, C = 21, 22, 23


class S:
    lane = "channel"

    def __init__(self, aid):
        self.account_id, self.launch_id = aid, bytes([aid]) * 16
        self.got = []

    def push(self, m):
        self.got.append(m)


def enter(rid, password=""):
    return b"\x31" + struct.pack("<II", rid, cr.ROOM_KEY) + cr.wstr8(password)


def with_password(create: bytes, pw: str) -> bytes:
    n = create[1]
    o = 2 + n + 10                       # name, u8 players, u32 score, u8 mode, u32 map
    assert create[o] == 0                # the recorded room had none
    return create[:o] + cr.wstr8(pw) + create[o + 1:]


def start(aid):
    return b"\x50" + bytes([aid])


class Base(unittest.TestCase):
    # the master's Playing bit as these tests were written with it (default off since Nov 15: MasterBit)
    # and the server's bots in a room without !bots, as they were written with (default none since
    # Nov 15: NoBotsUnlessAsked)
    settings = {"custom_rooms": True, "bots_per_team": 0, "room_master_state_bit": True, "room_default_bots": None}

    def setUp(self):
        cr.reset()
        parties.reset()
        self.addCleanup(cr.reset)
        self.addCleanup(parties.reset)
        self.s = {a: S(a) for a in (A, B, C)}
        self.maps = []
        for name, value in (("_channel_sessions", lambda: list(self.s.values())),
                            ("match_settings", lambda: dict(self.settings)),
                            ("progress_state", lambda aid, cached_only=False: None),
                            ("set_map", self.maps.append),
                            ("_live_match", lambda launch: None)):
            self.addCleanup(setattr, lf, name, getattr(lf, name))
            setattr(lf, name, value)
        saved = dict(lf._account_handle)
        self.addCleanup(lambda: (lf._account_handle.clear(), lf._account_handle.update(saved)))
        lf._account_handle.update({A: "Alpha", B: "Bravo", C: "Charlie"})
        for s in self.s.values():
            self.addCleanup(lf._match_mode.pop, s.launch_id, None)
            self.addCleanup(lf._rooms.pop, s.launch_id, None)
        self.addCleanup(lf._ROOM_KICKED.pop, "used", None)
        self.addCleanup(lf._ROOM_WORKER.clear)

    def make(self, create=CREATE_TDM, aid=A):
        out = lf.create_room(self.s[aid], create, lf._account_handle[aid])
        return out, cr.room_of(aid)

    def listed(self, aid=B):
        (msg,) = lf.room_list(self.s[aid])
        self.assertEqual(msg[:1], b"\x37")
        recs, o = [], 1
        while o < len(msg):
            rid, mode, status, key, sub = struct.unpack_from("<IBBII", msg, o)
            name, o = cr.read_wstr8(msg, o + 14)
            mp, players, mx, score, lock, created, _x = struct.unpack_from("<IBBIBQI", msg, o)
            o += 23
            recs.append(dict(id=rid, mode=mode, status=status, key=key, sub=sub, name=name,
                             map=mp, players=players, max=mx, score=score, lock=lock))
        return recs


class Messages(unittest.TestCase):
    def test_the_list_record_is_the_official_layout(self):
        # ChangeRoomInfo 3a from 41.rep (same record as RoomList 37)
        official = bytes.fromhex(
            "18002600010a01000000030000001e50006c00610079006500720048004c0027007300200052006f006f006d00"
            "e9030000030c6400000001982a86680000000000000000")
        room = {"id": 0x260018, "mode": 1, "status": 0x0A, "sub_type": 3, "name": "PlayerHL's Room",
                "map": 1001, "members": [1, 2, 3], "max": 12, "score": 100, "password": "x",
                "created": 0x68862A98}
        self.assertEqual(cr.list_record(room), official)

    def test_user_setting_layouts(self):
        # official 3c 02 03 "playerabcde" (04.rep) is the state form; ours uses kind 1
        official = bytes.fromhex("3c02031670006c00610079006500720061006200630064006500")
        self.assertEqual(cr.state_msg([("playerabcde", 3)])[2:], official[2:])
        self.assertEqual(cr.team_msg("P1AY", 0), b"\x3c\x00\x00\x08P\x001\x00A\x00Y\x00")
        self.assertEqual(cr.remove_user_msg("playerjmmr")[:2], b"\x34\x14")


class Create(Base):
    def test_a_created_room_is_listed_for_the_others(self):
        out, room = self.make()
        self.assertEqual(struct.unpack_from("<IB", out[0], 1), (room["id"], 1))
        name, o = cr.read_wstr8(out[0], 6)
        self.assertEqual(struct.unpack_from("<I", out[0], o)[0], 1022)     # the map, for joiners
        self.assertEqual([m[:1] for m in out[1:]], [b"\x3d", b"\x38"])
        (rec,) = self.listed()
        self.assertEqual((rec["id"], rec["mode"], rec["status"], rec["map"], rec["players"],
                          rec["max"], rec["score"], rec["lock"], rec["sub"]),
                         (room["id"], 1, cr.STATUS_WAITING, 1022, 1, 12, 100, 0, cr.SUB_EVERYONE))
        self.assertEqual(rec["name"], "Zorv.'s Room")

    def test_a_second_room_replaces_the_first(self):
        self.make()
        self.make()
        self.assertEqual(len(self.listed()), 1)

    def test_rooms_of_players_gone_are_dropped(self):
        self.make()
        del self.s[A]
        self.assertEqual(self.listed(), [])


class Join(Base):
    def test_join_and_the_others_see_the_newcomer(self):
        _out, room = self.make()
        out = lf.room_enter(self.s[B], enter(room["id"]), start, "Bravo")
        self.assertEqual(out[0][:5], b"\x31" + struct.pack("<I", room["id"]))
        users = out[1]
        self.assertEqual(users[:1], b"\x3d")
        self.assertIn("Alpha".encode("utf-16-le"), users)
        self.assertIn("Bravo".encode("utf-16-le"), users)
        self.assertEqual(out[2], cr.master_msg("Alpha"))
        self.assertEqual(self.s[A].got[-1][:1], b"\x33")
        self.assertIn("Bravo".encode("utf-16-le"), self.s[A].got[-1])
        self.assertEqual(cr.room_of(B)["teams"], {A: cr.TEAM_EDEN, B: cr.TEAM_NAF})
        self.assertEqual(self.listed(C)[0]["players"], 2)

    def test_enter_room_carries_the_waiting_status(self):
        """Nov 11, a player: members had a live Start button.
        The game shows them Ready only when EnterRoom's status byte (user
        info +0x184) is 1, ROOMSTAT_READY; ours sent 0."""
        made, room = self.make()
        out = lf.room_enter(self.s[B], enter(room["id"]), start, "Bravo")

        def status(msg):
            _name, o = cr.read_wstr8(msg, 6)
            return msg[o + 4]                       # after u32 map
        self.assertEqual(status(out[0]), cr.STATUS_WAITING)
        self.assertEqual(status(made[0]), cr.STATUS_WAITING)
        self.settings = dict(self.settings, room_enter_status=False)
        cr.leave(B)
        out = lf.room_enter(self.s[B], enter(room["id"]), start, "Bravo")
        self.assertEqual(status(out[0]), 0)

    def test_password_full_and_party_only(self):
        _out, room = self.make(with_password(CREATE_TDM, "pw1"))
        self.assertEqual(self.listed()[0]["lock"], 1)
        out = lf.room_enter(self.s[B], enter(room["id"], "nope"), start, "Bravo")
        self.assertEqual(out[0], b"\x1f\x1b\x00")                  # the game's "password is incorrect"
        self.assertEqual(out[1][:1], b"\x37")
        self.assertIsNone(cr.room_of(B))
        lf.room_enter(self.s[B], enter(room["id"], "pw1"), start, "Bravo")
        self.assertEqual(cr.room_of(B)["id"], room["id"])
        cr.update(A, max=2)
        out = lf.room_enter(self.s[C], enter(room["id"], "pw1"), start, "Charlie")
        self.assertIn("full".encode("utf-16-le"), out[0])
        out = lf.room_enter(self.s[C], enter(999), start, "Charlie")
        self.assertEqual(out[0], b"\x1f\x21\x00")                  # "no longer available to join"

    def test_friends_only_means_the_masters_party(self):
        _out, room = self.make()
        cr.update(A, sub_type=cr.SUB_FRIENDS)
        out = lf.room_enter(self.s[B], enter(room["id"]), start, "Bravo")
        self.assertIsNone(cr.room_of(B))
        self.assertEqual(out[0][:1], b"\x2b")
        parties.invite(A, B)
        parties.accept(B, A)
        lf.room_enter(self.s[B], enter(room["id"]), start, "Bravo")
        self.assertEqual(cr.room_of(B)["id"], room["id"])

    def test_friends_only_takes_the_masters_friends(self):
        _out, room = self.make()
        with mock.patch.object(lf.friends, "friends_of", lambda aid: {B: [A]}.get(aid, [])):
            for sub, on, aid, gets_in in ((cr.SUB_FRIENDS, False, B, False), (cr.SUB_FRIENDS, True, C, False),
                                          (cr.SUB_INVITED, True, B, False), (cr.SUB_FRIENDS, True, B, True)):
                self.settings = dict(Base.settings, friends=True, room_friends_join=on)
                cr.update(A, sub_type=sub)
                lf.room_enter(self.s[aid], enter(room["id"]), start, "Bravo")
                self.assertEqual(cr.room_of(aid) is not None, gets_in, (sub, on, aid))


def password_of(msg: bytes) -> str:
    """The password an EnterRoom 31 or a Settings answer 39 carries."""
    if msg[:1] == b"\x31":
        _name, o = cr.read_wstr8(msg, 6)
        return cr.read_wstr8(msg, o + 10)[0]        # u32 map, u8 status, u8 max, u32 score
    assert msg[:2] == b"\x39\x00"
    _name, o = cr.read_wstr8(msg, 2)
    return cr.read_wstr8(msg, o + 11)[0]            # u8 mode, u32 map, u8 max, u32 score, u8 lock


def setting_with(pw: str) -> bytes:
    from test_custom_room import SETTING
    o = 4 + SETTING[3] + 9                          # cmd, mode, name, u32 map, u8 max, u32 score
    assert SETTING[o] == 0
    return SETTING[:o] + cr.wstr8(pw) + SETTING[o + 1:]


class PasswordKept(Base):
    """Nov 9, a player's report. The game sends the password it was given back with every
    Settings Confirm; the server gave it an empty one."""

    def setUp(self):
        super().setUp()
        out, self.room = self.make(with_password(CREATE_TDM, "pw1"))
        self.assertEqual(password_of(out[0]), "pw1")                # the master's game has it
        out = lf.room_enter(self.s[B], enter(self.room["id"], "pw1"), start, "Bravo")
        self.assertEqual(password_of(out[0]), "")                   # a joiner's doesn't
        self.s[B].got.clear()

    def test_a_confirm_keeps_it_and_only_the_master_sees_it(self):
        mine = lf.room_setting(self.s[A], setting_with("pw1"))[0]      # (then the list again)
        self.assertEqual(password_of(mine), "pw1")
        theirs = self.s[B].got[0]
        self.assertEqual(password_of(theirs), "")
        self.assertEqual(cr.room_of(A)["password"], "pw1")
        self.assertEqual(self.listed(C)[0]["lock"], 1)

    def test_an_empty_one_takes_it_off(self):
        mine = lf.room_setting(self.s[A], setting_with(""))[0]
        self.assertEqual(cr.room_of(A)["password"], "")
        self.assertEqual(self.listed(C)[0]["lock"], 0)

    def test_a_new_master_gets_it(self):
        lf.room_leave(A)
        self.assertEqual(cr.room_of(B)["master"], B)
        sent = [m for m in self.s[B].got if m[:2] == b"\x39\x00"]
        self.assertEqual([password_of(m) for m in sent], ["pw1"])
        self.assertEqual(cr.setting_msg(cr.room_of(B)), sent[0].replace(cr.wstr8("pw1"), b"\x00"))


class InTheRoom(Base):
    def setUp(self):
        super().setUp()
        _out, self.room = self.make()
        lf.room_enter(self.s[B], enter(self.room["id"]), start, "Bravo")
        for s in self.s.values():
            s.got.clear()

    def test_team_and_ready_go_to_everyone(self):
        out = lf.room_user_setting(self.s[B], b"\x3c\x00\x01")
        self.assertEqual(out, [cr.team_msg("Bravo", 1)])
        self.assertEqual(self.s[A].got, out)
        self.assertEqual(lf.room_user_setting(self.s[B], b"\x3c\x01\x01"),
                         [cr.state_msg([("Bravo", cr.STATE_READY)])])
        self.assertEqual(lf.room_user_setting(self.s[A], b"\x3c\x01\x01"),
                         [cr.state_msg([("Alpha", cr.STATE_MASTER | cr.STATE_READY)])])

    def test_no_playing_bit_for_the_master_when_set_off(self):
        # Nov 9, a player: bit 1 is the game's Playing (gamepad icon), not the master
        self.settings = dict(self.settings, room_master_state_bit=False)
        self.assertEqual(lf.room_user_setting(self.s[A], b"\x3c\x01\x01"),
                         [cr.state_msg([("Alpha", cr.STATE_READY)])])
        users = lf.custom_room_users(cr.room_of(A))
        self.assertEqual(users[-1], cr.master_msg("Alpha"))          # RoomMaster still names them
        lf.room_leave(A)
        self.assertIn(cr.state_msg([("Bravo", 0)]), self.s[B].got)

    def test_the_masters_start_takes_everyone(self):
        self.assertEqual(lf.room_start(self.s[A], start), [start(A)])
        self.assertEqual(self.s[B].got, [start(B)])
        self.assertEqual(self.maps[-1], 1022)
        self.assertEqual(self.listed(C)[0]["status"], cr.STATUS_PLAYING)
        self.assertEqual(lf.room_team(B), cr.TEAM_NAF)
        # a newcomer goes straight into the match under way
        out = lf.room_enter(self.s[C], enter(self.room["id"]), start, "Charlie")
        self.assertEqual(out[-1], start(C))
        self.assertEqual(self.s[A].got, [])                        # nobody is told in a match

    def test_start_waits_for_everyone_ready(self):
        """Nov 11, a player: a report ("room_start_all_ready")."""
        self.settings = dict(self.settings, room_start_all_ready=True)
        out = lf.room_start(self.s[A], start)
        self.assertEqual(len(out), 1)
        self.assertIn("Bravo".encode("utf-16-le"), out[0])         # who isn't Ready
        self.assertEqual(self.s[B].got, [])
        lf.room_start(self.s[B], start)                             # Bravo's Start = Ready
        self.s[B].got.clear()
        self.assertEqual(lf.room_start(self.s[A], start), [start(A)])
        self.assertEqual(self.s[B].got, [start(B)])

    def test_a_rooms_match_here_is_private(self):
        # Nov 7, a player: Quick Play joined their room's match
        self.addCleanup(lf._ROOM_MATCH.clear)
        lf._ROOM_MATCH.clear()
        self.assertFalse(lf._private_match_here())
        lf.room_start(self.s[A], start)
        self.assertEqual(lf._ROOM_MATCH["room"], self.room["id"])
        self.assertTrue(lf._private_match_here())          # loading
        self.settings = dict(self.settings, private_room_matches=False)
        self.assertFalse(lf._private_match_here())

    def test_back_in_the_lobby_after_the_match_is_out_of_the_room(self):
        # Nov 6, a player: the game goes to the lobby after a custom
        # match (return_room 0); the room stayed listed as playing, and
        # entering it again started a new match alone
        self.assertEqual(lf.room_start(self.s[A], start), [start(A)])
        self.assertEqual(lf.exit_game(self.s[A]), [])
        self.assertIsNone(cr.room_of(A))
        self.assertEqual(cr.room_of(B)["master"], B)                # still playing
        lf.exit_game(self.s[B])
        self.assertIsNone(cr.room_of(B))
        self.assertEqual(self.listed(C), [])                        # closed, not listed
        # an ExitGame with no room, or from a room still waiting, changes nothing
        self.make()
        self.assertEqual(lf.exit_game(self.s[A]), [])
        self.assertEqual(cr.room_of(A)["status"], cr.STATUS_WAITING)

    def test_no_start_into_another_modes_match(self):
        # Oct 30, a player: a Pistol TDM room started during a Search and
        # Destroy was played by the game with the room's rules
        self.addCleanup(setattr, lf, "_running_mode", lf._running_mode)
        lf._running_mode = lambda launch: 5
        self.assertEqual(lf.room_start(self.s[A], start), [])
        lines = self.s[B].got                       # the whole room hears why (one line or more)
        self.assertTrue(lines and all(m[:1] == b"\x2b" for m in lines))
        self.assertEqual(self.s[A].got[-len(lines):], lines)
        line = b"".join(lines)
        self.assertIn("Search and Destroy".encode("utf-16-le"), line)
        self.assertEqual(self.listed(C)[0]["status"], cr.STATUS_WAITING)

    def test_no_start_of_a_mode_on_a_map_without_it(self):
        # Nov 3, a player: a Capture the Flag room on Tower had both
        # flags in the middle of the map and no capture could count
        cr.update(A, mode=53, map=1019)
        self.assertEqual(lf.room_start(self.s[A], start), [])
        lines = self.s[B].got                       # the whole room hears why (one line or more)
        self.assertTrue(lines and all(m[:1] == b"\x2b" for m in lines))
        self.assertEqual(self.s[A].got[-len(lines):], lines)
        line = b"".join(lines)
        self.assertIn("Tower".encode("utf-16-le"), line)
        self.assertIn("Mart".encode("utf-16-le"), line)
        self.assertEqual(self.maps, [1022])                         # set at creation only
        self.assertEqual(self.listed(C)[0]["status"], cr.STATUS_WAITING)
        # on a map that has it, it starts
        cr.update(A, map=1006)
        self.assertEqual(lf.room_start(self.s[A], start), [start(A)])
        self.assertEqual(self.maps[-1], 1006)

    def test_no_start_of_the_gun_range(self):
        # Nov 6, a player: a room set to Gun Range (101, map 14)
        # started a match of nothing on the server's last map (Station, Mart)
        for mode, map_id in ((101, 14), (1, 14), (101, 1022)):
            cr.update(A, mode=mode, map=map_id)
            self.s[A].got.clear()
            self.s[B].got.clear()
            self.assertEqual(lf.room_start(self.s[A], start), [], (mode, map_id))
            lines = self.s[B].got                       # the whole room hears why (one line or more)
            self.assertTrue(lines and all(m[:1] == b"\x2b" for m in lines))
            self.assertEqual(self.s[A].got[-len(lines):], lines)
            line = b"".join(lines)
            self.assertIn("Gun Range".encode("utf-16-le"), line)
            self.assertIn("Play screen".encode("utf-16-le"), line)
            self.assertEqual(self.listed(C)[0]["status"], cr.STATUS_WAITING)
        self.assertEqual(self.maps, [1022])                             # set at creation only
        # switched back to a mode the server plays, it starts
        cr.update(A, mode=1, map=1022)
        self.assertEqual(lf.room_start(self.s[A], start), [start(A)])
        self.assertEqual(self.maps[-1], 1022)

    def test_another_mode_running_the_room_gets_a_free_worker(self):
        # Nov 2, a player: with match workers (Europe) a room of another
        # mode starts its own match there, on its map, with its picked teams
        self.addCleanup(setattr, lf, "_running_mode", lf._running_mode)
        self.addCleanup(setattr, lf, "_free_worker", lf._free_worker)
        lf._running_mode = lambda launch: 5
        lf._free_worker = lambda: 2
        lf.room_user_setting(self.s[B], b"\x3c\x00\x01")              # Bravo picks NAF
        sent = []
        out = lf.room_start(self.s[A], start, lambda ss, i, m, mp, h, t: sent.append((ss.account_id, i, m, mp, h, t)) or True)
        self.assertEqual(out, [])
        mode = cr.room_of(A)["mode"]
        self.assertEqual([x[0] for x in sent], [A, B])                    # the master first
        self.assertTrue(all(x[1] == 2 and x[2] == mode and x[3] == 1022 for x in sent))
        self.assertEqual(sent[1][4:], ("Bravo", 1))
        self.assertEqual(self.listed(C)[0]["status"], cr.STATUS_PLAYING)
        # no free worker: the room waits, as before
        lf._free_worker = lambda: None
        cr.set_status(self.room["id"], cr.STATUS_WAITING)
        self.assertEqual(lf.room_start(self.s[A], start, lambda *x: True), [])
        self.assertIn("Search and Destroy".encode("utf-16-le"), b"".join(self.s[A].got[-2:]))

    def test_a_worker_keeps_the_rooms_team(self):
        self.addCleanup(lf._WORKER_TEAM.clear)
        self.addCleanup(setattr, lf, "WORKER_INDEX", lf.WORKER_INDEX)
        lf.WORKER_INDEX = 1
        lf._WORKER_TEAM[B] = 0
        self.assertEqual(lf.room_team(B), 0)

    def test_no_start_into_someone_elses_match_of_the_same_mode(self):
        # Nov 6, a player: a new room's Start put them in another player's running
        # match (a room for two, with a password): a report
        from sightline_dev import matchstate
        self.addCleanup(setattr, lf, "_running_mode", lf._running_mode)
        self.addCleanup(setattr, lf, "_free_worker", lf._free_worker)
        lf._running_mode = lambda launch: cr.room_of(A)["mode"]
        lf._free_worker = lambda: None
        self.assertEqual(lf.room_start(self.s[A], start, lambda *x: True), [])
        lines = self.s[B].got                       # the whole room hears why (one line or more)
        self.assertTrue(lines and all(m[:1] == b"\x2b" for m in lines))
        self.assertEqual(self.s[A].got[-len(lines):], lines)
        line = b"".join(lines)
        self.assertIn("no free match slot".encode("utf-16-le"), line)
        self.assertEqual(self.listed(C)[0]["status"], cr.STATUS_WAITING)
        # with a free match worker the room gets a match of its own there
        lf._free_worker = lambda: 3
        sent = []
        self.assertEqual(lf.room_start(self.s[A], start, lambda ss, i, *x: sent.append((ss.account_id, i)) or True), [])
        self.assertEqual(sent, [(A, 3), (B, 3)])
        # the room's own match (Bravo in it): the master goes back in
        cr.set_status(self.room["id"], cr.STATUS_WAITING)
        p, _ = matchstate.MATCH.join(self.s[B].launch_id, B, "Bravo", self.s[B])
        self.addCleanup(matchstate.MATCH.leave, p.launch_id)
        self.s[B].got.clear()
        self.assertEqual(lf.room_start(self.s[A], start), [start(A)])
        self.assertEqual(self.s[B].got, [])                          # already in it

    def test_a_members_start_marks_them_ready(self):
        # Nov 5, a player: a report (the test server: an invited player's Start put them alone in a match)
        out = lf.room_start(self.s[B], start)
        self.assertEqual(out[0], cr.state_msg([("Bravo", cr.STATE_READY)]))
        self.assertEqual(out[1][:1], b"\x2b")
        self.assertIn("Alpha".encode("utf-16-le"), out[1])                # who can start
        self.assertNotIn(start(B), out)
        self.assertEqual(self.s[A].got, [out[0]])                          # the master sees them ready
        self.assertEqual(self.listed(C)[0]["status"], cr.STATUS_WAITING)
        out = lf.room_start(self.s[B], start)                              # again: not ready
        self.assertEqual(out[0], cr.state_msg([("Bravo", 0)]))
        # a room whose match is under way: a member's Start joins it
        cr.set_status(self.room["id"], cr.STATUS_PLAYING)
        self.assertEqual(lf.room_start(self.s[B], start), [start(B)])

    def test_a_members_start_without_the_rule(self):
        self.settings = dict(self.settings, room_master_starts=False)
        self.assertEqual(lf.room_start(self.s[B], start), [start(B)])

    def test_the_master_leaves_and_the_room_carries_on(self):
        lf.room_leave(A)
        self.assertEqual(self.s[B].got, [cr.remove_user_msg("Alpha"), cr.master_msg("Bravo"),
                                         cr.state_msg([("Bravo", cr.STATE_MASTER)])])
        self.assertEqual(cr.room_of(B)["master"], B)
        lf.room_leave(B)
        self.assertEqual(self.listed(C), [])

    def test_quitting_the_game_leaves_the_room(self):
        gone = self.s.pop(B)
        lf.on_disconnect(gone)
        self.assertEqual(cr.room_of(A)["members"], [A])
        self.assertEqual(self.s[A].got[-1], cr.remove_user_msg("Bravo"))

    def test_settings_go_to_the_members(self):
        from test_custom_room import SETTING
        out = lf.room_setting(self.s[A], SETTING)
        self.assertEqual(self.s[B].got, out)
        room = cr.room_of(A)
        self.assertEqual((room["mode"], room["map"], room["score"]), (0x43, 1004, 70))
        self.assertEqual(room["sub_type"], cr.SUB_EVERYONE)        # 0 in the request: kept
        # Nov 10, a player: the list again, for the new mode / map
        self.assertEqual([m[:1] for m in out], [b"\x39", b"\x3d", b"\x38"])
        self.settings = dict(self.settings, room_offline_put_back=False)      # (else the room keeps its mode)
        room["mode"] = 101                                          # switched to the Gun Range
        out = lf.room_setting(self.s[A], SETTING[:2] + bytes([101]) + SETTING[3:])
        self.assertNotIn("[BOT] ".encode("utf-16-le"), out[1])


class Invites(InTheRoom):
    """InviteChannelRoom 73 (Nov 5: an invite did nothing on the
    invited player's side; the server took no 73 at all)."""

    def invite(self, frm, name):
        return lf.room_invite(self.s[frm], b"\x73\x00" + cr.wstr8(name), start, lf._account_handle[frm])

    def answer(self, aid, yes, rid, frm):
        return lf.room_invite(self.s[aid], b"\x73\x02" + bytes([1 if yes else 0]) + struct.pack("<II", rid, frm),
                              start, lf._account_handle[aid])

    def test_the_invited_player_gets_the_popup_and_joins_on_yes(self):
        rid = self.room["id"]
        self.assertIn("Invitation sent to Charlie", lines(self.invite(A, "charlie")))
        (pop,) = self.s[C].got
        # the game's reader (0x1402de020): u8 0, u32, u32, wstr8 name (up to 0x21 bytes)
        self.assertEqual(pop[:2], b"\x73\x00")
        self.assertEqual(struct.unpack_from("<II", pop, 2), (rid, A))
        name, o = cr.read_wstr8(pop, 10)
        self.assertEqual((name, o, pop[10] <= 0x21), ("Alpha", len(pop), True))
        self.s[A].got.clear(); self.s[B].got.clear()
        out = self.answer(C, True, rid, A)
        self.assertEqual(out[0][:1], b"\x31")                   # in the room
        self.assertIn(C, cr.room_of(A)["members"])
        self.assertTrue(any(m[:1] == b"\x33" for m in self.s[A].got))    # the others see the newcomer
        self.assertEqual(self.answer(C, True, rid, A)[:1] and lines(self.answer(C, True, rid, A)),
                         "That invitation has run out.")

    def test_an_invitation_opens_a_password_or_invited_only_room(self):
        with cr._lock:
            cr._ROOMS[self.room["id"]].update(password="secret", sub_type=cr.SUB_INVITED)
        self.invite(A, "Charlie")
        out = self.answer(C, True, self.room["id"], A)
        self.assertEqual(out[0][:1], b"\x31")
        # without one: still closed
        self.assertNotEqual(lf.room_enter(self.s[C], enter(self.room["id"]), start, "Charlie")[0][:1], b"\x33")

    def test_no_and_the_inviter_is_told(self):
        self.invite(A, "Charlie")
        self.assertEqual(self.answer(C, False, self.room["id"], A), [])
        self.assertIn("Charlie declined", lines(self.s[A].got))
        self.assertNotIn(C, cr.room_of(A)["members"])

    def test_refusals(self):
        self.assertIn("no player called", lines(self.invite(A, "Nobody")))
        self.assertIn("yourself", lines(self.invite(A, "Alpha")))
        self.assertIn("in your room already", lines(self.invite(A, "Bravo")))
        self.assertIn("first", lines(self.invite(C, "Alpha")))      # C has no room
        del self.s[C]
        self.assertIn("isn't in the lobby", lines(self.invite(A, "Charlie")))
        self.assertEqual(self.answer(B, True, 999, A), [lf._server_line("That invitation has run out.")])

    def test_off_with_rooms_off(self):
        self.settings = dict(self.settings, custom_rooms=False)
        self.assertEqual(self.invite(A, "Charlie"), [])


def lines(msgs):
    out = []
    for m in msgs:
        if m[:1] == b"\x2b":
            n1 = m[2]
            o = 3 + n1
            out.append(m[o + 1:o + 1 + m[o]].decode("utf-16le"))
    return " | ".join(out)


class KickBots(InTheRoom):
    """Nov 4, a player's report. The kick
    (39 02 <wstr8 name>) was read as a settings change."""
    settings = {"custom_rooms": True, "bots_per_team": 3, "room_master_state_bit": True, "room_default_bots": None}

    def kick(self, aid, name):
        return lf.room_command(self.s[aid], b"\x39\x02" + cr.wstr8(name))

    def bot_names(self, msgs):
        users = msgs[0]
        return [n for n in lf.bots.BOT_DISPLAY_NAMES.values() if cr.wstr8("[BOT] " + n)[1:] in users]

    def test_the_master_kicks_a_bot(self):
        eden = lf.bots.BOT_DISPLAY_NAMES.get(lf.bots.NPC_NAMES[1][0], lf.bots.NPC_NAMES[1][0])
        before = lf.custom_room_users(self.room)
        self.assertIn(cr.wstr8("[BOT] " + eden)[1:], before[0])
        out = self.kick(A, "[BOT] " + eden)
        self.assertNotIn(cr.wstr8("[BOT] " + eden)[1:], out[0])
        self.assertEqual(self.s[B].got, out)                      # the others see it too
        room = cr.room_of(A)
        self.assertEqual(room["kicked_bots"], {"1": [eden]})
        self.assertEqual((room["mode"], room["map"]), (self.room["mode"], self.room["map"]))   # settings kept
        # the match the room starts has one bot fewer on that side, not that one
        lf.room_start(self.s[A], start)
        pend = lf._ROOM_KICKED.get("pending")
        self.assertEqual(pend["kicked"], {1: [eden]})
        lf._ROOM_KICKED.pop("pending", None)

    def test_a_duel_room_shows_only_the_bot_that_would_play(self):
        # Nov 7, a player: a Duel room listed three bots a side, and
        # after they kicked them a bot still played beside them in the 1v1
        room = cr.room_of(A)
        room["mode"] = lf.DUEL
        room["teams"][A], room["teams"][B] = lf.ROOM_TEAM_EDEN, lf.ROOM_TEAM_NAF
        self.assertEqual(self.bot_names(lf.custom_room_users(room)), [])      # 1v1: no bot
        room["members"].remove(B)
        naf = lf.bots.BOT_DISPLAY_NAMES.get(lf.bots.NPC_NAMES[0][0], lf.bots.NPC_NAMES[0][0])
        self.assertEqual(self.bot_names(lf.custom_room_users(room)), [naf])   # alone: one, facing you
        room["kicked_bots"] = {"0": [naf]}
        self.assertEqual(self.bot_names(lf.custom_room_users(room)), [])

    def test_the_list_has_as_many_bots_as_the_match(self):
        # Nov 9, a player's report: six bots a side listed beside them
        room = cr.room_of(A)
        room["bots"] = 6
        room["mode"] = 61                                           # Team Deathmatch
        room["members"].remove(B)
        room["teams"][A] = lf.ROOM_TEAM_EDEN
        names = self.bot_names(lf.custom_room_users(room))
        self.assertEqual(len(names), 11)                            # 5 beside them, 6 facing them: 12 in all
        eden = [lf.bots.BOT_DISPLAY_NAMES.get(n, n) for n in lf.bots.NPC_NAMES[1][:6]]
        self.assertEqual(sum(1 for n in names if n in eden), 5)
        with mock.patch.object(lf, "match_settings", lambda: dict(self.settings, room_bots_as_match=False)):
            self.assertEqual(len(self.bot_names(lf.custom_room_users(room))), 12)

    def test_a_room_for_two_lists_and_plays_no_bots(self):
        # Nov 13, a player and their friend: Max Players 2, one a side, and
        # bots still played (the room screen shows no row past its places)
        room = cr.room_of(A)
        room["max"] = 2
        room["teams"][A], room["teams"][B] = lf.ROOM_TEAM_EDEN, lf.ROOM_TEAM_NAF
        self.assertEqual(lf.room_bot_caps(room), {0: 0, 1: 0})
        self.assertEqual(self.bot_names(lf.custom_room_users(room)), [])
        room["members"].remove(B)
        self.assertEqual(lf.room_bot_caps(room), {0: 1, 1: 0})            # alone: one facing you
        room["max"] = 12
        self.assertIsNone(lf.room_bot_caps(room))                         # big enough: as before
        cr.update(A, max=2)
        cr.set_team(A, lf.ROOM_TEAM_EDEN)
        cr.set_team(B, lf.ROOM_TEAM_NAF)
        room = cr.room_of(A)
        self.addCleanup(lf._ROOM_KICKED.pop, "pending", None)
        lf.room_start(self.s[A], start)
        self.assertEqual(lf._ROOM_KICKED["pending"]["caps"], {0: 0, 1: 0})
        self.assertEqual(lf._ROOM_KICKED["pending"]["members"], [A, B])
        with mock.patch.object(lf, "match_settings", lambda: dict(self.settings, room_max_bots=False)):
            self.assertIsNone(lf.room_bot_caps(room))

    def test_the_caps_go_to_a_worker(self):
        cr.update(A, max=2)
        cr.set_team(A, lf.ROOM_TEAM_EDEN)
        cr.set_team(B, lf.ROOM_TEAM_NAF)
        self.addCleanup(setattr, lf, "_running_mode", lf._running_mode)
        self.addCleanup(setattr, lf, "_free_worker", lf._free_worker)
        lf._running_mode = lambda launch: 5
        lf._free_worker = lambda: 2
        sent = []
        lf.room_start(self.s[A], start,
                      lambda ss, i, m, mp, h, t, kicked=None: sent.append(kicked) or True)
        self.assertEqual(sent[0], {"caps": {"0": 0, "1": 0}, "members": [A, B]})
        launch = bytes([A]) * 16
        info = dict(lf._MATCH_INFO)
        self.addCleanup(lambda: (lf._MATCH_INFO.clear(), lf._MATCH_INFO.update(info)))
        self.addCleanup(lf._ROOM_KICKED.pop, "pending", None)
        self.addCleanup(lf._region.pop, A, None)
        self.addCleanup(lambda: lf._live_sessions.pop(id(lf._WORKER_LOBBY.pop(launch, None)), None))
        lf._worker_ctx(launch, {"a": A, "mode": 3, "map": 1021, "handle": "Alpha", "kicked": sent[0]})
        pend = lf._ROOM_KICKED["pending"]
        self.assertEqual((pend["kicked"], pend["caps"], pend["members"]), ({}, {0: 0, 1: 0}, [A, B]))

    def test_no_bots_in_a_gun_range_room(self):
        room = cr.room_of(A)
        room["mode"] = 101                                          # the Gun Range: the player's own game
        self.assertEqual(self.bot_names(lf.custom_room_users(room)), [])
        room["mode"], room["map"] = 61, 14                          # its map with another mode
        self.assertEqual(self.bot_names(lf.custom_room_users(room)), [])

    def test_kicked_bots_go_with_a_room_sent_to_a_worker(self):
        # Nov 5: a Front Line room with twelve bots
        # kicked went to a match worker and every bot played (a player)
        eden = lf.bots.BOT_DISPLAY_NAMES.get(lf.bots.NPC_NAMES[1][0], lf.bots.NPC_NAMES[1][0])
        self.kick(A, "[BOT] " + eden)
        self.addCleanup(setattr, lf, "_running_mode", lf._running_mode)
        self.addCleanup(setattr, lf, "_free_worker", lf._free_worker)
        lf._running_mode = lambda launch: 5
        lf._free_worker = lambda: 2
        sent = []
        out = lf.room_start(self.s[A], start,
                            lambda ss, i, m, mp, h, t, kicked=None: sent.append((ss.account_id, kicked)) or True)
        self.assertEqual(out, [])
        self.assertEqual(sent, [(A, {"1": [eden], "members": [A, B]}), (B, {"1": [eden], "members": [A, B]})])
        self.assertNotIn("pending", lf._ROOM_KICKED)                  # not this process's match
        # the worker keeps them for its match's setup
        launch = bytes([A]) * 16
        info = dict(lf._MATCH_INFO)
        self.addCleanup(lambda: (lf._MATCH_INFO.clear(), lf._MATCH_INFO.update(info)))
        self.addCleanup(lf._ROOM_KICKED.pop, "pending", None)
        self.addCleanup(lf._region.pop, A, None)
        self.addCleanup(lambda: lf._live_sessions.pop(id(lf._WORKER_LOBBY.pop(launch, None)), None))
        lf._worker_ctx(launch, {"a": A, "mode": 3, "map": 1021, "handle": "Alpha", "kicked": {"1": [eden]}})
        self.assertEqual(lf._ROOM_KICKED["pending"]["kicked"], {1: [eden]})

    def test_a_room_without_kicks_goes_to_a_worker_as_before(self):
        self.addCleanup(setattr, lf, "_running_mode", lf._running_mode)
        self.addCleanup(setattr, lf, "_free_worker", lf._free_worker)
        lf._running_mode = lambda launch: 5
        lf._free_worker = lambda: 2
        sent = []
        lf.room_start(self.s[A], start, lambda ss, i, m, mp, h, t: sent.append(ss.account_id) or True)
        self.assertEqual(sent, [A, B])

    def test_only_the_master_kicks_and_players_are_not_kicked(self):
        eden = lf.bots.BOT_DISPLAY_NAMES.get(lf.bots.NPC_NAMES[1][0], lf.bots.NPC_NAMES[1][0])
        self.assertEqual(self.kick(B, "[BOT] " + eden), [])
        out = self.kick(A, "Bravo")
        self.assertEqual(len(out), 1)                              # a server line, nothing else
        self.assertIn(B, cr.room_of(A)["members"])
        self.assertNotIn("kicked_bots", cr.room_of(A))


class KickPlayers(InTheRoom):
    """Nov 21, a player's PUG room: the master's X on real players
    only got "isn't possible yet". match_settings "room_kick_players"."""
    settings = dict(InTheRoom.settings, room_kick_players=True)

    def kick(self, aid, name):
        return lf.room_command(self.s[aid], b"\x39\x02" + cr.wstr8(name))

    def test_the_master_kicks_a_player(self):
        self.kick(A, "Bravo")
        room = cr.room_of(A)
        self.assertNotIn(B, room["members"])
        self.assertIsNone(cr.room_of(B))
        self.assertIn(cr.remove_user_msg("Bravo"), self.s[A].got)              # the master sees them go
        self.assertEqual(self.s[B].got[0][:1], b"\x32")                         # Bravo's game leaves the room
        self.assertIn(b"\x2e", self.s[B].got)
        # and can't walk straight back in
        out = lf.room_enter(self.s[B], enter(room["id"]), start, "Bravo")
        self.assertIsNone(cr.room_of(B))

    def test_only_the_master(self):
        self.kick(B, "Alpha")
        self.assertIn(A, cr.room_of(B)["members"])

    def test_not_yourself(self):
        self.kick(A, "Alpha")
        self.assertEqual(cr.room_of(A)["master"], A)

    def test_off_as_before(self):
        self.settings = dict(InTheRoom.settings)
        out = self.kick(A, "Bravo")
        self.assertIn(B, cr.room_of(A)["members"])
        self.assertTrue(out)                                                    # the "not yet" line


class Off(Base):
    settings = {}

    def test_off_by_default(self):
        out = lf.create_room(self.s[A], CREATE_TDM, "Alpha")
        self.assertEqual(struct.unpack_from("<I", out[0], 1)[0], 1)        # as before: room 1
        self.assertIsNone(cr.room_of(A))
        self.assertEqual(lf.room_list(self.s[B]), [])
        self.assertEqual(lf.room_enter(self.s[B], enter(101), start, "Bravo"), [])
        self.assertEqual(lf.room_user_setting(self.s[B], b"\x3c\x00\x01"), [])
        self.assertEqual(lf.room_start(self.s[A], start), [start(A)])


class PartyRoomFollow(Base):
    """Nov 11, a player's report: the leader's new room takes the party members in the lobby."""
    settings = {"custom_rooms": True, "bots_per_team": 0, "parties": True, "party_room_follow": True}

    def setUp(self):
        super().setUp()
        parties.invite(A, B)
        parties.accept(B, A)

    def test_the_members_come_into_the_leaders_room(self):
        _out, room = self.make()
        self.assertEqual(lf.party_room_follow(A, start), [B])
        self.assertEqual(cr.room_of(B)["id"], room["id"])
        self.assertEqual(self.s[B].got[0][:1], b"\x31")                 # its room screen
        self.assertTrue(any(m[:1] == b"\x33" for m in self.s[A].got))   # the leader sees them come
        self.assertIsNone(cr.room_of(C))                                 # not in the party

    def test_not_a_member_already_in_a_room_or_a_members_room(self):
        self.make(aid=C)
        lf.room_enter(self.s[B], enter(cr.room_of(C)["id"]), start, "Bravo")
        self.make()
        self.assertEqual(lf.party_room_follow(A, start), [])
        self.assertEqual(cr.room_of(B)["master"], C)
        self.assertEqual(lf.party_room_follow(B, start), [])             # not the leader

    def test_setting_off(self):
        self.settings = dict(self.settings, party_room_follow=False)
        self.make()
        lf.party_room_follow_later(self.s[A], start)
        import time as _t
        _t.sleep(lf.PARTY_ROOM_FOLLOW_DELAY + 0.2)
        self.assertIsNone(cr.room_of(B))



class NoBotsUnlessAsked(Base):
    """Nov 15, the owner's report"""
    settings = dict(Base.settings, room_default_bots=0, bots_per_team=6)

    def test_no_bots_listed_or_played_without_bots(self):
        room = {"members": [A], "teams": {A: 1}, "mode": 1, "max": 12, "master": A, "bots": None,
                "status": 0, "kicked_bots": {}, "ready": [], "id": 1, "name": "r", "password": "", "score": 100}
        self.assertEqual(lf._room_per_team(room), 0)
        self.assertEqual(lf._room_per_team(dict(room, bots=4)), 4)
        users = lf.custom_room_users(room)[0]
        self.assertNotIn("[BOT]".encode("utf-16le"), users)
        self.settings = dict(self.settings, room_default_bots=None)
        self.assertEqual(lf._room_per_team(room), 6)            # the server's, as before

if __name__ == "__main__":
    unittest.main()


class WorkerMap(unittest.TestCase):
    def test_a_worker_match_only_on_a_map_its_mode_has(self):
        # Nov 3 (a player): a Capture the Flag Quick Play room
        # took the map of the Team Deathmatch loading on the server, Tower,
        # and its match worker played Capture the Flag there
        saved = lf._QP.get("room")
        self.addCleanup(lambda: lf._QP.__setitem__("room", saved) if saved is not None else lf._QP.pop("room", None))
        lf._QP["room"] = {"mode": 53, "winner": 1019, "done": True, "members": {}}
        m = lf._worker_room_map(53)
        self.assertTrue(lf.map_fits_mode(53, m), m)
        lf._QP["room"] = {"mode": 53, "winner": 1020, "done": True, "members": {}}
        self.assertEqual(lf._worker_room_map(53), 1020)


class ChatBots(KickBots):
    """(Nov 7): "!bots 0" to "!bots 6" in the room chat sets the bots a side."""

    def say(self, aid, text):
        t = text.encode("utf-16le")
        return lf.chat_command(self.s[aid], b"\x2b\x00" + bytes([len(t)]) + t + b"\x00\x00",
                               lambda s: lf._account_handle.get(s.account_id, "Player"))

    def test_no_bots(self):
        eden = lf.bots.BOT_DISPLAY_NAMES.get(lf.bots.NPC_NAMES[1][0], lf.bots.NPC_NAMES[1][0])
        self.kick(A, "[BOT] " + eden)
        out = self.say(A, "!bots 0")
        self.assertEqual(self.bot_names(out), [])
        self.assertIn("No bots".encode("utf-16le"), out[-1])
        self.assertEqual(self.bot_names(self.s[B].got[-2:]), [])          # the others' list too
        room = cr.room_of(A)
        self.assertEqual(room["bots"], 0)
        self.assertNotIn("kicked_bots", room)                             # the kicks start over
        self.addCleanup(lf._ROOM_KICKED.pop, "pending", None)
        lf.room_start(self.s[A], start)
        self.assertEqual(lf._ROOM_KICKED["pending"]["per_team"], 0)

    def test_more_bots_than_the_server_default(self):
        out = self.say(A, "!bots 5")
        self.assertEqual(len(self.bot_names(out)), 10)
        self.assertEqual(lf._room_per_team(cr.room_of(A)), 5)
        # a kick after it takes one off that side
        eden = lf.bots.BOT_DISPLAY_NAMES.get(lf.bots.NPC_NAMES[1][0], lf.bots.NPC_NAMES[1][0])
        self.assertEqual(len(self.bot_names(self.kick(A, "[BOT] " + eden))), 9)

    def test_only_the_master_and_only_0_to_6(self):
        out = self.say(B, "!bots 0")
        self.assertIn("Room master".encode("utf-16le"), out[-1])
        self.assertNotIn("bots", cr.room_of(A))
        out = self.say(A, "!bots 7")
        self.assertIn("3 bots a side".encode("utf-16le"), out[-1])        # the server's default
        self.assertNotIn("bots", cr.room_of(A))
        self.say(A, "!bots 2")
        self.assertIn("2 bots a side".encode("utf-16le"), self.say(A, "!bots")[-1])

    def test_a_duel_room_with_no_bots(self):
        self.say(A, "!bots 0")
        room = cr.room_of(A)
        room["mode"] = lf.DUEL
        room["members"].remove(B)
        self.assertEqual(self.bot_names(lf.custom_room_users(room)), [])

    def test_the_number_goes_to_a_worker(self):
        self.say(A, "!bots 1")
        self.addCleanup(setattr, lf, "_running_mode", lf._running_mode)
        self.addCleanup(setattr, lf, "_free_worker", lf._free_worker)
        lf._running_mode = lambda launch: 5
        lf._free_worker = lambda: 2
        sent = []
        lf.room_start(self.s[A], start,
                      lambda ss, i, m, mp, h, t, kicked=None: sent.append((ss.account_id, kicked)) or True)
        self.assertEqual(sent, [(A, {"n": 1, "members": [A, B]}), (B, {"n": 1, "members": [A, B]})])
        launch = bytes([A]) * 16
        info = dict(lf._MATCH_INFO)
        self.addCleanup(lambda: (lf._MATCH_INFO.clear(), lf._MATCH_INFO.update(info)))
        self.addCleanup(lf._ROOM_KICKED.pop, "pending", None)
        self.addCleanup(lf._region.pop, A, None)
        self.addCleanup(lambda: lf._live_sessions.pop(id(lf._WORKER_LOBBY.pop(launch, None)), None))
        lf._worker_ctx(launch, {"a": A, "mode": 3, "map": 1021, "handle": "Alpha", "kicked": {"n": 1}})
        self.assertEqual(lf._ROOM_KICKED["pending"]["kicked"], {})
        self.assertEqual(lf._ROOM_KICKED["pending"]["per_team"], 1)

    def test_the_split_and_the_fill_in(self):
        self.assertEqual(lf.ffa_bot_split(lf.FFA_MODES[0] if isinstance(lf.FFA_MODES, (list, tuple)) else sorted(lf.FFA_MODES)[0], 1, 0),
                         {0: 0, 1: 0})
        saved = lf.bots._STATE.get("room_per_team")
        self.addCleanup(lf.bots._STATE.__setitem__, "room_per_team", saved)
        lf.bots._STATE["room_per_team"] = 0
        self.assertEqual(lf._bots_fill_in(0, 1), [])                      # a leaver's place stays empty


class ChatMode(Base):
    """Nov 4, a player: TDM Rank, Secure Point Rank, Pistol CTF and Crossbow
    Battle aren't in the game's Create Match list: "!mode <name>"."""

    def say(self, aid, text):
        t = text.encode("utf-16le")
        return lf.chat_command(self.s[aid], b"\x2b\x00" + bytes([len(t)]) + t + b"\x00\x00",
                               lambda s: lf._account_handle.get(s.account_id, "Player"))

    def test_the_master_picks_crossbow(self):
        self.make()
        out = self.say(A, "!mode crossbow")
        self.assertEqual(cr.room_of(A)["mode"], 65)
        self.assertEqual(out[0][:2], b"\x39\x00")
        self.assertEqual(out[0][3 + out[0][2]], 65)          # the panel's mode (39 00, u8 n, name, u8 mode)
        self.assertIn(cr.room_of(A)["map"], lf.mode_rule(65)["maps"])
        self.assertEqual(lf._match_mode[self.s[A].launch_id], 65)
        self.assertEqual(cr.room_of(A)["score"], 70)     # the mode's own, not the TDM room's 100

    def test_pistol_random_is_drawn_at_once(self):
        self.make()
        self.say(A, "!mode pistolrandom")
        self.assertIn(cr.room_of(A)["mode"], (64, 67, 68))

    def test_a_map_without_the_mode_is_changed(self):
        self.make()                                          # Rust: no Pistol CTF there
        self.say(A, "!mode pistolctf")
        room = cr.room_of(A)
        self.assertEqual(room["mode"], 68)
        self.assertIn(room["map"], lf.mode_rule(68)["maps"])

    def test_plain_ctf(self):
        # (Dec 16) Capture the Flag isn't in Create Match's list
        self.make()
        self.say(A, "!mode ctf")
        room = cr.room_of(A)
        self.assertEqual(room["mode"], 53)
        self.assertIn(room["map"], lf.mode_rule(53)["maps"])

    def test_only_the_master(self):
        self.make()
        lf.join_room(self.s[B], enter(cr.room_of(A)["id"])) if hasattr(lf, "join_room") else None
        out = self.say(B, "!mode tdmrank")
        self.assertIn("room master".encode("utf-16le"), out[-1])
        self.assertEqual(cr.room_of(A)["mode"], 1)

    def test_the_list(self):
        out = self.say(A, "!mode")
        self.assertIn("!mode crossbow".encode("utf-16le"), out[0])
        self.assertIn("Event modes: !mode shotgun".encode("utf-16le"), out[1])
        text = "Event modes: !mode " + ", ".join(lf.EVENT_CHAT_MODES) + "."
        self.assertLessEqual(len(text), 127)

    def test_event_modes_by_name(self):
        # (Dec 17) the Quick Play event modes no Create Match list shows, played in a room for the 100% check
        for word, mode in (("shotgun", 70), ("rocketman", 62), ("snowball", 69), ("snipersolo", 71),
                           ("gdm", 56), ("Gun Death Match", 56), ("frontline", 3), ("pistoltdm", 67)):
            self.make()
            out = self.say(A, "!mode " + word)
            room = cr.room_of(A)
            self.assertEqual(room["mode"], mode, word)
            self.assertIn(room["map"], lf.mode_maps(mode), word)
            self.assertEqual(out[0][:2], b"\x39\x00", word)


class RoomRespawn(InTheRoom):
    """Nov 13, a player's report. The Options tab isn't read yet; the room
    master's "!respawn fixed" sets it."""
    say = ChatBots.say

    def test_the_master_sets_fixed_and_it_goes_with_the_match(self):
        out = self.say(A, "!respawn fixed")
        self.assertIn("Fixed respawn".encode("utf-16le"), out[-1])
        self.assertTrue(cr.room_of(A)["fixed_respawn"])
        self.assertIn("Fixed respawn".encode("utf-16le"), self.s[B].got[-1])
        self.assertIn("Room master".encode("utf-16le"), self.say(B, "!respawn fixed")[-1])
        self.addCleanup(lf._ROOM_KICKED.pop, "pending", None)
        lf.room_start(self.s[A], start)
        self.assertTrue(lf._ROOM_KICKED["pending"]["fixed_respawn"])

    def test_random_again_and_to_a_worker(self):
        self.say(A, "!respawn fixed")
        self.say(A, "!respawn random")
        self.assertFalse(cr.room_of(A)["fixed_respawn"])
        self.say(A, "!respawn fixed")
        self.addCleanup(setattr, lf, "_running_mode", lf._running_mode)
        self.addCleanup(setattr, lf, "_free_worker", lf._free_worker)
        lf._running_mode = lambda launch: 5
        lf._free_worker = lambda: 2
        sent = []
        lf.room_start(self.s[A], start, lambda ss, i, m, mp, h, t, kicked=None: sent.append(kicked) or True)
        self.assertEqual(sent[0]["respawn"], "fixed")
        launch = bytes([A]) * 16
        info = dict(lf._MATCH_INFO)
        self.addCleanup(lambda: (lf._MATCH_INFO.clear(), lf._MATCH_INFO.update(info)))
        self.addCleanup(lf._ROOM_KICKED.pop, "pending", None)
        self.addCleanup(lf._region.pop, A, None)
        self.addCleanup(lambda: lf._live_sessions.pop(id(lf._WORKER_LOBBY.pop(launch, None)), None))
        lf._worker_ctx(launch, {"a": A, "mode": 3, "map": 1021, "handle": "Alpha", "kicked": sent[0]})
        self.assertTrue(lf._ROOM_KICKED["pending"]["fixed_respawn"])
        self.assertEqual(lf._ROOM_KICKED["pending"]["kicked"], {})

    def test_where_a_side_respawns(self):
        pool = {"all": [[0, 0, 0]], "team_a": [[1, 0, 0]], "team_b": [[2, 0, 0]]}
        saved = lf.bots._STATE.get("fixed_respawn")
        self.addCleanup(lf.bots._STATE.__setitem__, "fixed_respawn", saved)
        lf.bots._STATE["fixed_respawn"] = False
        self.assertEqual(lf.bots.respawn_points(pool, 1), [[0, 0, 0]])
        lf.bots._STATE["fixed_respawn"] = True
        self.assertEqual(lf.bots.respawn_points(pool, 1), [[1, 0, 0]])
        self.assertEqual(lf.bots.respawn_points(pool, 0), [[2, 0, 0]])


class RoomOptions(InTheRoom):
    """Nov 13: the Options tab's Fixed Respawn and friendly fire, read from
    the blocks a player's rooms sent on the test server (rooms 180-182)."""
    CREATE = bytes.fromhex("01010000803f00c82f4900002041000000c8420000803f000002000000e803000000000000ffb80b00000000000000000000000000000000000000000000000003000000")
    FIXED = bytes.fromhex("01010000803f00c82f4900000000000000c8420000803f000001000000e803000000000000ffb80b000000000000000000000000000000000000000000000000")
    FF = bytes.fromhex("01010000803f00c82f4900000000000000c8420000803f000002000000e803000000000000ffb80b000000000000000000000000000000000000000000000001")

    def test_the_blocks(self):
        # (Nov 25) Max HP and Respawn Invincibility time as made; (Nov 26) Respawn delay 1 s, HP regeneration x1
        same = {"max_hp": 100, "protect_ms": 3000, "respawn_ms": 1000, "regen_pct": 100,
                # (Nov 26) no Respawn delay penalty, no Respawn limit (255), no Head shot only / Skill limitation,
                # every weapon type Used
                "death_delay_ms": 0, "lives": 0, "headshot_only": 0, "skill_limit": 0, "bans": 0,
                # (Dec 6) no Drone Limit, Death point penalty or Head shot bonus, Highlight Used, battle points x1
                "drone_limit": 0, "death_bp_pct": 0, "headshot_bp": 0, "highlight_off": 0, "bp_rate_pct": 100}
        self.assertEqual(lf.room_options(self.CREATE, trailer=4), dict(same, fixed_respawn=False, friendly_fire=False))
        self.assertEqual(lf.room_options(self.FIXED), dict(same, fixed_respawn=True, friendly_fire=False))
        self.assertEqual(lf.room_options(self.FF), dict(same, fixed_respawn=False, friendly_fire=True))
        self.assertIsNone(lf.room_options(b""))
        self.assertIsNone(lf.room_options(self.CREATE))          # read at the wrong end

    # (Nov 25) their Free for All room's block: Max HP 1, Respawn Invincibility 1 s
    CUSTOM_FFA = bytes.fromhex("01000000803f00002041000000803f0000803f000001000000e803000000000000ffe8030000f0000000000000000000000000000000000000000000")

    def test_hp_and_invincibility(self):
        self.assertEqual(lf.room_options(self.CUSTOM_FFA),
                         {"fixed_respawn": True, "friendly_fire": False, "max_hp": 1, "protect_ms": 1000,
                          "respawn_ms": 1000, "regen_pct": 100, "death_delay_ms": 0, "lives": 0,
                          "headshot_only": 0, "skill_limit": 0, "bans": lf.ROOM_BAN_SECONDARY,   # Secondary: Unused
                          "drone_limit": 0, "death_bp_pct": 0, "headshot_bp": 0, "highlight_off": 0,
                          "bp_rate_pct": 100})

    def delay_regen(self, delay_ms, regen):
        """CUSTOM_FFA with another Respawn delay (+0x58) and HP regeneration rate (+0x38)"""
        b = bytearray(self.CUSTOM_FFA)
        o = len(b) - lf.ROOM_OPTS_TAIL
        struct.pack_into("<f", b, o + 4, regen)
        struct.pack_into("<I", b, o + 14, delay_ms)
        return bytes(b)

    def test_respawn_delay_and_regen(self):
        opts = lf.room_options(self.delay_regen(10000, 0.5))
        self.assertEqual((opts["respawn_ms"], opts["regen_pct"]), (10000, 50))
        opts = lf.room_options(self.delay_regen(500, 11.0))              # out of the game's ranges: not read
        self.assertNotIn("respawn_ms", opts)
        self.assertNotIn("regen_pct", opts)

    def test_respawn_delay_and_regen_go_with_the_match(self):
        lf._apply_room_options(self.s[A], self.delay_regen(10000, 0.0), mode=2)
        room = dict(cr.room_of(A), mode=2)
        self.assertEqual((room["respawn_ms"], room["regen_pct"]), (10000, 0))
        on = {"room_times": True, "room_hp_protect": True, "room_respawn_regen": True}
        with mock.patch.object(lf, "match_settings", lambda: on):
            self.assertEqual(lf._room_times_asked(room),
                             {"max_hp": 1, "protect_ms": 1000, "respawn_ms": 10000, "regen_pct": 0})
            same = dict(room, respawn_ms=1000, regen_pct=100)
            self.assertEqual(lf._room_times_asked(same), {"max_hp": 1, "protect_ms": 1000})
        with mock.patch.object(lf, "match_settings", lambda: {"room_times": True, "room_hp_protect": True}):
            self.assertEqual(lf._room_times_asked(room), {"max_hp": 1, "protect_ms": 1000})   # setting off

    def test_the_match_takes_them(self):
        names = ("RESPAWN_DELAY_SECONDS", "PLAYER_RESPAWN_SECONDS", "BOT_RESPAWN_SECONDS")
        saved = {n: getattr(lf.bots, n) for n in names}
        keys = ("room_times", "room_regen", "room_bot_hp", "room_respawn_undo")
        had = {k: (k in lf.bots._STATE, lf.bots._STATE.get(k)) for k in keys}
        bots_saved = dict(lf.bots._STATE["bots"])

        def restore():
            for n, v in saved.items():
                setattr(lf.bots, n, v)
            for k, (h, v) in had.items():
                if h:
                    lf.bots._STATE[k] = v
                else:
                    lf.bots._STATE.pop(k, None)
            lf.bots._STATE["bots"].clear()
            lf.bots._STATE["bots"].update(bots_saved)
        self.addCleanup(restore)
        lf.bots._STATE["bots"].clear()
        lf.bots._STATE["bots"][9001] = {"hp": 100.0}
        lf.bots._STATE["bots"][9002] = {"hp": 500.0, "max_hp": 500.0}        # a cyborg keeps its own
        lf.bots.apply_rules(lf.mode_rule(1))                                 # TDM: delay 1 s, force 5 s
        lf.bots._STATE["room_times"] = {"max_hp": 250, "respawn_ms": 10000, "regen_pct": 0}
        with mock.patch.object(lf, "match_settings", lambda: {"room_bot_hp": True}):
            lf._room_respawn_regen_hp()
        self.assertEqual((lf.bots.RESPAWN_DELAY_SECONDS, lf.bots.PLAYER_RESPAWN_SECONDS,
                          lf.bots.BOT_RESPAWN_SECONDS), (10.0, 10.0, 10.0))
        self.assertEqual(lf.bots._STATE["room_regen"], 0.0)
        self.assertEqual(lf.bots.regen_tick(time.monotonic() + 999.0), [])  # no healing in this room
        self.assertEqual(lf.bots._STATE["bots"][9001]["hp"], 250.0)
        self.assertEqual(lf.bots._STATE["bots"][9002]["hp"], 500.0)
        self.assertEqual(lf.bots.bot_full_hp(lf.bots._STATE["bots"][9001]), 250.0)
        self.assertEqual(lf.bot_mode_info(1, 0)[10:14], struct.pack("<I", 10000))   # the death countdown
        # the next match: an SND-like mode whose rules set no timers gets the old ones back
        lf.bots._STATE["room_times"] = None
        with mock.patch.object(lf, "match_settings", lambda: {"room_bot_hp": True}):
            lf._room_respawn_regen_hp()
        self.assertEqual((lf.bots.RESPAWN_DELAY_SECONDS, lf.bots.PLAYER_RESPAWN_SECONDS,
                          lf.bots.BOT_RESPAWN_SECONDS), (1.0, 5.0, 5.0))
        self.assertIsNone(lf.bots._STATE["room_regen"])
        self.assertIsNone(lf.bots._STATE["room_bot_hp"])
        self.assertEqual(lf.bots.bot_full_hp({}), lf.bots.BOT_HP)

    def test_hp_and_invincibility_go_with_the_match(self):
        lf._apply_room_options(self.s[A], self.CUSTOM_FFA, mode=2)
        room = cr.room_of(A)
        self.assertEqual((room["max_hp"], room["protect_ms"]), (1, 1000))
        room = dict(room, mode=2)
        with mock.patch.object(lf, "match_settings", lambda: {"room_times": True, "room_hp_protect": True}):
            self.assertEqual(lf._room_times_asked(room), {"max_hp": 1, "protect_ms": 1000})
            same = dict(room, max_hp=100, protect_ms=3000)                  # the mode's own: nothing to carry
            self.assertIsNone(lf._room_times_asked(same))
        with mock.patch.object(lf, "match_settings", lambda: {"room_times": True}):
            self.assertIsNone(lf._room_times_asked(room))                  # setting off

    def test_room_values_in_the_match(self):
        saved = lf.bots._STATE.get("room_times", "absent")
        def restore():
            if saved == "absent":
                lf.bots._STATE.pop("room_times", None)
            else:
                lf.bots._STATE["room_times"] = saved
        self.addCleanup(restore)
        lf.bots._STATE["room_times"] = {"max_hp": 1, "protect_ms": 0}
        self.assertEqual(lf.room_value("protect_ms"), 0)                     # no invincibility counts
        with mock.patch.object(lf.cyborg, "active", lambda: False):
            self.assertEqual(lf._max_hp(5), 1)
        lf.bots._STATE["room_times"] = None
        self.assertIsNone(lf.room_value("max_hp"))

    def test_confirmed_options_go_with_the_match(self):
        lf._apply_room_options(self.s[A], self.FIXED)
        self.assertTrue(cr.room_of(A)["fixed_respawn"])
        lf._apply_room_options(self.s[A], self.FF)
        room = cr.room_of(A)
        self.assertEqual((room["fixed_respawn"], room["friendly_fire"]), (False, True))
        lf._apply_room_options(self.s[B], self.FIXED)             # not the master: nothing
        self.assertFalse(cr.room_of(A)["fixed_respawn"])
        self.addCleanup(lf._ROOM_KICKED.pop, "pending", None)
        lf.room_start(self.s[A], start)
        self.assertTrue(lf._ROOM_KICKED["pending"]["friendly_fire"])
        with mock.patch.object(lf, "match_settings", lambda: dict(self.settings, room_options=False)):
            lf._apply_room_options(self.s[A], self.FIXED)
        self.assertFalse(cr.room_of(A)["fixed_respawn"])


class MasterBit(Base):
    """Nov 15 (a player): bit 1 of a room player's state is
    the game's PlayerStatus_Playing (its gamepad icon), so the room master
    no longer gets it unless room_master_state_bit is set."""
    settings = {"custom_rooms": True, "bots_per_team": 0}

    def test_the_master_isnt_shown_playing(self):
        _out, room = self.make()
        out = lf.room_enter(self.s[B], enter(room["id"]), start, "Bravo")
        users = out[1]
        self.assertEqual(lf._room_state(cr.room_of(A), A), 0)
        self.assertEqual(lf._room_state(cr.room_of(A), B), 0)
        self.assertIn("Alpha".encode("utf-16-le"), users)
        self.settings = dict(self.settings, room_master_state_bit=True)
        self.assertEqual(lf._room_state(cr.room_of(A), A), cr.STATE_MASTER)
