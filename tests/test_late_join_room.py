# SPDX-License-Identifier: AGPL-3.0-only
"""Late join (m43, a player): the room list shows the match being joined."""

from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import login_flow, matchstate  # noqa: E402

bots = login_flow.bots


def names(msg: bytes) -> list:
    """(name, team) of each record in a UserList 3d."""
    out, o = [], 1
    while o < len(msg):
        n = msg[o]
        name = msg[o + 1:o + 1 + n].decode("utf-16-le")
        o += 1 + n
        o += 1 + msg[o]                      # clan
        team = msg[o]
        o += 4                               # team, state, u16 level
        o += 1 + msg[o]                      # text
        o += 11
        out.append((name, team))
    return out


class P:
    def __init__(self, lid, aid, entity):
        self.launch_id, self.account_id, self.entity = lid, aid, entity


class LateJoinRoom(unittest.TestCase):
    def setUp(self):
        matchstate.MATCH.players.clear()
        self.addCleanup(matchstate.MATCH.players.clear)
        self.p = P(b"A" * 16, 9001, 0x2001)
        matchstate.MATCH.players[self.p.launch_id] = self.p
        login_flow._round_clock[self.p.launch_id] = 1.0
        login_flow._match_mode[self.p.launch_id] = 1
        login_flow._account_handle[9001] = "Alpha"
        bots._PLAYERS[0x2001] = {"team": 1}
        self._bots = bots._STATE.get("bots")
        bots._STATE["bots"] = {0x3001: {"team": 0, "name": "Bear"}, 0x3002: {"team": 1, "name": "Noah"}}

    def tearDown(self):
        bots._STATE["bots"] = self._bots or {}
        bots._PLAYERS.pop(0x2001, None)
        for d in (login_flow._round_clock, login_flow._match_mode):
            d.pop(self.p.launch_id, None)

    def test_lists_the_running_match(self):
        msgs = login_flow.running_room_users("Newbie", b"B" * 16, 1)
        got = names(msgs[0])
        self.assertIn(("Alpha", 1), got)
        self.assertIn(("[BOT] Bear", 0), got)
        self.assertIn(("[BOT] Noah", 1), got)
        self.assertEqual(got[0][0], "Newbie")
        self.assertEqual(got[0][1], 0)                     # the team with fewer players: NAF
        self.assertEqual(msgs[1][1:], login_flow._wstr("Alpha"))

    def test_the_bot_the_newcomer_replaces_is_left_out(self):
        # Nov 4, a player: seven on one side and a scroll bar. Alpha and five
        # bots on EDEN, six bots on NAF: the newcomer goes to NAF and takes
        # a bot's place (the dead one first), six a side
        bots._STATE["bots"] = {}
        for i in range(5):
            bots._STATE["bots"][0x3100 + i] = {"team": 1, "name": "E%d" % i, "hp": 100}
        for i in range(6):
            bots._STATE["bots"][0x3200 + i] = {"team": 0, "name": "N%d" % i, "hp": 0 if i == 2 else 100}
        got = names(login_flow.running_room_users("Newbie", b"B" * 16, 1)[0])
        self.assertEqual(sum(1 for _n, t in got if t == 0), 6)
        self.assertEqual(sum(1 for _n, t in got if t == 1), 6)
        self.assertNotIn(("[BOT] N2", 0), got)
        self.assertIn(("[BOT] N5", 0), got)
        # with room to spare nobody is left out
        bots._STATE["bots"].pop(0x3205)
        bots._STATE["bots"].pop(0x3204)
        got = names(login_flow.running_room_users("Newbie", b"B" * 16, 1)[0])
        self.assertEqual(sum(1 for _n, t in got if t == 0), 5)

    def test_not_a_custom_rooms_match(self):
        # Nov 9, a player: Quick Play never joins a custom
        # room's match, so its players aren't listed in the Quick Play room
        saved = login_flow._private_match_here
        self.addCleanup(setattr, login_flow, "_private_match_here", saved)
        login_flow._private_match_here = lambda launch=None: True
        self.assertIsNone(login_flow.running_room_users("Newbie", b"B" * 16, 1))
        login_flow._private_match_here = lambda launch=None: False
        self.assertIsNotNone(login_flow.running_room_users("Newbie", b"B" * 16, 1))

    def test_other_mode_or_no_match(self):
        self.assertIsNone(login_flow.running_room_users("Newbie", b"B" * 16, 5))
        self.assertIsNone(login_flow.running_room_users("Alpha", self.p.launch_id, 1))


class LateJoinParty(unittest.TestCase):
    """Nov 21 (a player): joining a match under way with a party, the list showed the
    newcomer and the match but not the party mate coming in with them."""
    def setUp(self):
        self.lr = LateJoinRoom("test_lists_the_running_match")
        self.lr.setUp()
        self.addCleanup(self.lr.tearDown)
        bots._STATE["bots"] = {}
        for i in range(5):
            bots._STATE["bots"][0x3100 + i] = {"team": 1, "name": "E%d" % i, "hp": 100}
        for i in range(6):
            bots._STATE["bots"][0x3200 + i] = {"team": 0, "name": "N%d" % i, "hp": 100}
        login_flow._account_handle[9101] = "player-c3a165"
        login_flow._account_handle[9102] = "player-835c08"
        saved = (login_flow.parties_on, login_flow.parties.members, login_flow._session_of)
        def restore():
            login_flow.parties_on, login_flow.parties.members, login_flow._session_of = saved
        self.addCleanup(restore)
        login_flow.parties_on = lambda: True
        login_flow.parties.members = lambda aid: [9101, 9102] if aid in (9101, 9102) else []
        login_flow._session_of = lambda aid, launch_id=None: object()

    def test_the_party_mate_is_listed_in_a_bots_place(self):
        got = names(login_flow.running_room_users("player-c3a165", b"M" * 16, 1, 9101)[0])
        self.assertEqual(got[0], ("player-c3a165", 0))                # fewer real players: NAF
        self.assertIn(("player-835c08", 0), got)                     # a tie with Alpha's EDEN: a player's side
        self.assertEqual(sum(1 for _n, t in got if t == 0), 6)
        self.assertEqual(sum(1 for _n, t in got if t == 1), 6)

    def test_a_mate_already_in_the_match_or_offline_is_not_added(self):
        login_flow._session_of = lambda aid, launch_id=None: None
        got = [n for n, _t in names(login_flow.running_room_users("player-c3a165", b"M" * 16, 1, 9101)[0])]
        self.assertNotIn("player-835c08", got)

    def test_setting_off(self):
        saved = login_flow.match_settings
        self.addCleanup(setattr, login_flow, "match_settings", saved)
        login_flow.match_settings = lambda: dict(saved(), room_list_party=False)
        got = [n for n, _t in names(login_flow.running_room_users("player-c3a165", b"M" * 16, 1, 9101)[0])]
        self.assertNotIn("player-835c08", got)

    def test_with_party_mates_places_by_real_players(self):
        E, N = login_flow.ROOM_TEAM_EDEN, login_flow.ROOM_TEAM_NAF
        entries = [("A", E, 2, 1, ""), ("B", E, 1, 1, ""), ("[BOT] x", N, 1, 1, ""), ("[BOT] y", E, 1, 1, "")]
        out, placed = login_flow._with_party_mates(0, entries, ["C", "D", "A"])
        self.assertEqual(placed, [("C", N), ("D", N)])       # NAF had only the newcomer; "A" is in already
        self.assertNotIn(("[BOT] x", N, 1, 1, ""), out)
        self.assertIn(("[BOT] y", E, 1, 1, ""), out)


class LateJoinFreeForAll(unittest.TestCase):
    """Nov 6 (a player): a Gun Game joined under way listed only them and a fresh
    set of bots, not the player already in it. Free For All, Gun Game and
    Sniper Solo list the match too: nobody has a side, so the newcomer goes
    first and everyone fills the two columns turn about."""
    def setUp(self):
        matchstate.MATCH.players.clear()
        self.addCleanup(matchstate.MATCH.players.clear)
        self.p = P(b"G" * 16, 9002, 0x2002)
        matchstate.MATCH.players[self.p.launch_id] = self.p
        login_flow._round_clock[self.p.launch_id] = 1.0
        login_flow._match_mode[self.p.launch_id] = login_flow.GUNGAME
        login_flow._account_handle[9002] = "Gamma"
        self._bots = bots._STATE.get("bots")
        bots._STATE["bots"] = {}

    def tearDown(self):
        bots._STATE["bots"] = self._bots or {}
        for d in (login_flow._round_clock, login_flow._match_mode):
            d.pop(self.p.launch_id, None)

    def fill(self, n0, n1, dead=()):
        for i in range(n0):
            bots._STATE["bots"][0x3300 + i] = {"team": 0, "name": "N%d" % i, "hp": 0 if i in dead else 100}
        for i in range(n1):
            bots._STATE["bots"][0x3400 + i] = {"team": 1, "name": "E%d" % i, "hp": 100}

    def test_gun_game_lists_the_player_and_the_bots(self):
        self.fill(5, 5)
        msgs = login_flow.running_room_users("Newbie", b"N" * 16, login_flow.GUNGAME)
        got = names(msgs[0])
        self.assertEqual(got[0], ("Newbie", login_flow.ROOM_TEAM_EDEN))
        self.assertEqual(got[1], ("Gamma", login_flow.ROOM_TEAM_NAF))
        self.assertEqual(len(got), 12)                       # Gun Game: 12 players, nobody left out
        self.assertEqual(sum(1 for n, _t in got if n.startswith("[BOT] ")), 10)
        cols = [t for _n, t in got]
        self.assertEqual(cols.count(login_flow.ROOM_TEAM_EDEN), cols.count(login_flow.ROOM_TEAM_NAF))
        self.assertIn(b"Gamma".decode().encode("utf-16-le"), msgs[1])   # the master: the match's player

    def test_the_bot_the_newcomer_replaces_is_left_out(self):
        self.fill(6, 5, dead={2})                            # 2 + 11 bots for 12 places
        got = [n for n, _t in names(login_flow.running_room_users("Newbie", b"N" * 16, login_flow.GUNGAME)[0])]
        self.assertEqual(len(got), 12)
        self.assertNotIn("[BOT] N2", got)                    # the bigger side's dead one goes first
        self.assertIn("[BOT] N5", got)

    def test_free_for_all_and_another_mode(self):
        login_flow._match_mode[self.p.launch_id] = 2
        self.fill(3, 3)
        got = names(login_flow.running_room_users("Newbie", b"N" * 16, 2)[0])
        self.assertEqual([n for n, _t in got][:2], ["Newbie", "Gamma"])
        self.assertEqual(len(got), 8)
        self.assertIsNone(login_flow.running_room_users("Newbie", b"N" * 16, login_flow.GUNGAME))


class WorkerMatch(unittest.TestCase):
    """Nov 5 (m43): a match under way in a match worker showed the
    newcomer and a fresh set of bots. The worker sends its list with its
    status, and the lobby shows it."""
    def setUp(self):
        self.lr = LateJoinRoom("test_lists_the_running_match")
        self.lr.setUp()
        self.addCleanup(self.lr.tearDown)
        self.lr.p.handle = "Alpha"

    def test_the_worker_sends_its_list_and_the_lobby_shows_it(self):
        import json
        st = json.loads(json.dumps(login_flow.worker_status()))       # as it crosses the local socket
        self.assertEqual(st["room"][0], 0)                             # a newcomer goes to NAF
        self.assertIn(["Alpha", 1, 2, 1, ""], st["room"][1])
        matchstate.MATCH.players.clear()                               # the lobby process has no match

        class R:
            def ready(self):
                return [(2, st)]
        saved = (login_flow._router, login_flow._worker_for)
        self.addCleanup(lambda: setattr(login_flow, "_router", saved[0]))
        self.addCleanup(lambda: setattr(login_flow, "_worker_for", saved[1]))
        login_flow._router = lambda: R()
        login_flow._worker_for = lambda launch, aid, mode: (2, 1024)
        msgs = login_flow._worker_room_users("Newbie", b"B" * 16, None, 1)
        got = names(msgs[0])
        self.assertEqual(got[0], ("Newbie", 0))
        self.assertIn(("Alpha", 1), got)
        self.assertIn(("[BOT] Bear", 0), got)
        self.assertEqual(msgs[1][1:], login_flow._wstr("Alpha"))
        # another mode there, or a new match (no map yet): no list
        self.assertIsNone(login_flow._worker_room_users("Newbie", b"B" * 16, None, 5))
        login_flow._worker_for = lambda launch, aid, mode: (2, None)
        self.assertIsNone(login_flow._worker_room_users("Newbie", b"B" * 16, None, 1))


if __name__ == "__main__":
    unittest.main()
