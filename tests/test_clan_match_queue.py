# SPDX-License-Identifier: AGPL-3.0-only
"""Dec 17: the Clan Match queue (mode 35) behind match_settings "clan_match_queue".
gamemode_info.xml mode 35: partymin / partymax 5, playermin 10, level 30, random_mode 59, nine maps."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import login_flow as lf  # noqa: E402
from sightline_dev import clanqueue as cq  # noqa: E402

A = [900101, 900102, 900103, 900104, 900105]      # clan 10 "Alpha"
B = [900201, 900202, 900203, 900204, 900205]      # clan 20 "Bravo"
C = [900301]                                       # clan 10 too (a second Alpha party)
NOCLAN = 900401
CLAN = {**{a: {"id": 10, "name": "Alpha"} for a in A + C}, **{b: {"id": 20, "name": "Bravo"} for b in B}}


def clan_of(a):
    return CLAN.get(int(a))


def qp(*modes) -> bytes:
    return b"\x41\x00" + bytes([len(modes)]) + bytes(modes)


class Session:
    def __init__(self, aid):
        self.account_id, self.launch_id, self.pushed = aid, 7000000 + aid, []

    def push(self, m):
        self.pushed.append(m)


class Queue(unittest.TestCase):
    def setUp(self):
        cq.reset()
        self.addCleanup(cq.reset)

    def test_who_may_queue(self):
        lv = lambda a: 30                                                  # noqa: E731
        self.assertEqual(cq.check(A[0], A, clan_of, lv)[0]["id"], 10)
        self.assertEqual(cq.check(A[0], A[:4], clan_of, lv), (None, "size"))
        self.assertEqual(cq.check(A[0], A[:4] + B[:1], clan_of, lv), (None, "clans"))
        self.assertEqual(cq.check(A[0], A[:4] + [NOCLAN], clan_of, lv), (None, "no_clan"))
        self.assertEqual(cq.check(B[0], A, clan_of, lv), (None, "leader"))
        self.assertEqual(cq.check(A[0], A, clan_of, lambda a: 29 if a == A[3] else 30), (None, "level"))

    def entry(self, members, clan, at=0.0):
        return {"leader": members[0], "members": members, "clan": clan, "name": str(clan), "at": at}

    def test_two_clans_make_a_match_one_waits(self):
        self.assertIsNone(cq.enqueue(self.entry(A, 10, 1.0)))
        self.assertIsNone(cq.enqueue(self.entry(C * 5, 10, 2.0)))           # same clan: no match against itself
        first, second = cq.enqueue(self.entry(B, 20, 3.0))
        self.assertEqual((first["clan"], second["clan"]), (10, 20))
        self.assertEqual(first["leader"], A[0])                             # the oldest waiting party
        self.assertEqual([e["leader"] for e in cq.waiting()], [C[0]])

    def test_queueing_again_replaces(self):
        cq.enqueue(self.entry(A, 10, 1.0))
        cq.enqueue(self.entry(A, 10, 5.0))
        self.assertEqual([e["at"] for e in cq.waiting()], [5.0])

    def test_expiry_and_leaving(self):
        cq.enqueue(self.entry(A, 10, 1.0))
        self.assertIsNone(cq.expire(A[0], 0.5))                             # an older search: not this one
        self.assertIsNotNone(cq.expire(A[0], 1.0))
        cq.enqueue(self.entry(B, 20, 2.0))
        self.assertEqual(cq.leave(B[3])["leader"], B[0])
        self.assertEqual(cq.waiting(), [])

    def test_maps_are_the_nine(self):
        self.assertEqual(len(cq.MAPS), 9)
        self.assertIn(cq.pick_map(), cq.MAPS)
        self.assertEqual(cq.pick_map(lambda m: m == 1028), 1028)
        self.assertIsNone(cq.pick_map(lambda m: False))


class Glue(unittest.TestCase):
    def setUp(self):
        cq.reset()
        lf.parties.reset()
        self.settings = {"clans": True, "parties": True, "custom_rooms": True, "clan_match_queue": True,
                         "clan_match_queue_wait_s": 3600}
        self.sessions = {}
        self.rooms = []
        patches = {
            "match_settings": lambda: dict(self.settings),
            "_party_level_of": lambda a: 31,
            "_session_of": lambda a: self.sessions.setdefault(a, Session(a)),
            "_clan_queue_busy": lambda members: None,
            "_clan_queue_room": lambda first, second: self.rooms.append((first, second)) or {"id": 1},
            "_log_event": lambda *a, **k: None,
        }
        for name, new in patches.items():
            saved = getattr(lf, name)
            setattr(lf, name, new)
            self.addCleanup(setattr, lf, name, saved)
        saved_clan_of = lf.clans.clan_of
        lf.clans.clan_of = clan_of
        self.addCleanup(setattr, lf.clans, "clan_of", saved_clan_of)
        self.addCleanup(cq.reset)
        self.addCleanup(lf.parties.reset)

    def party(self, members):
        for m in members[1:]:
            self.assertEqual(lf.parties.invite(members[0], m, limit=lf.party_limit(members[0], m)), "")
            self.assertIsNotNone(lf.parties.accept(m, members[0], limit=lf.party_limit(members[0], m)))

    def test_party_of_five_only_for_one_clan_with_the_queue_on(self):
        self.assertEqual(lf.party_limit(A[0], A[1]), 5)
        self.assertEqual(lf.party_limit(A[0], B[0]), lf.parties.MAX_MEMBERS)
        self.party(A)
        self.assertEqual(len(lf.parties.members(A[0])), 5)
        self.settings["clan_match_queue"] = False
        self.assertEqual(lf.party_limit(A[0], A[1]), lf.parties.MAX_MEMBERS)

    def test_default_party_is_still_four(self):
        lf.parties.reset()
        for m in B[1:4]:
            lf.parties.invite(B[0], m)
            lf.parties.accept(m, B[0])
        self.assertEqual(lf.parties.invite(B[0], B[4]), "full")

    def test_off_or_not_ticked_is_as_before(self):
        self.assertIsNone(lf.clan_quick_play(Session(A[0]), qp(1, 5)))
        self.settings["clan_match_queue"] = False
        self.assertIsNone(lf.clan_quick_play(Session(A[0]), qp(35)))

    def test_refusals(self):
        out = lf.clan_quick_play(Session(A[0]), qp(35))                        # alone: not 5
        self.assertEqual(out[0], lf.CLAN_QUEUE_NO)
        self.assertEqual(cq.waiting(), [])
        self.party(A)
        out = lf.clan_quick_play(Session(A[1]), qp(35))                        # a member, not the leader
        self.assertEqual(out[0], lf.CLAN_QUEUE_NO)
        self.assertEqual(cq.waiting(), [])

    def test_one_party_waits_two_make_a_match(self):
        self.party(A)
        self.party(B)
        out = lf.clan_quick_play(Session(A[0]), qp(35))
        self.assertEqual(out[0], lf.CLAN_QUEUE_NO)
        self.assertEqual([e["leader"] for e in cq.waiting()], [A[0]])
        self.assertEqual(self.rooms, [])
        me = Session(B[0])
        out = lf.clan_quick_play(me, qp(35))
        self.assertTrue(out)
        self.assertEqual(me.pushed[0], lf.CLAN_QUEUE_NO)                       # the search screen closes first
        self.assertEqual(len(self.rooms), 1)
        first, second = self.rooms[0]
        self.assertEqual((first["clan"], second["clan"]), (10, 20))
        self.assertEqual(cq.waiting(), [])

    def test_a_two_account_test_with_party_1(self):
        self.settings.update(clan_match_queue_party=1, clan_match_queue_level=1)
        lf.clan_quick_play(Session(A[0]), qp(35))
        lf.clan_quick_play(Session(B[0]), qp(35))
        self.assertEqual([(f["members"], s["members"]) for f, s in self.rooms], [([A[0]], [B[0]])])

    def test_level_30_from_the_game(self):
        self.party(A)
        saved = lf._party_level_of
        lf._party_level_of = lambda a: 29
        self.addCleanup(setattr, lf, "_party_level_of", saved)
        lf.clan_quick_play(Session(A[0]), qp(35))
        self.assertEqual(cq.waiting(), [])

    def test_another_search_leaves_the_queue(self):
        self.party(A)
        lf.clan_quick_play(Session(A[0]), qp(35))
        self.assertIsNone(lf.clan_quick_play(Session(A[0]), qp(1)))
        self.assertEqual(cq.waiting(), [])


class Room(unittest.TestCase):
    """_clan_queue_room against the real custom rooms, with the game-facing calls stubbed."""

    def setUp(self):
        self.settings = {"clans": True, "parties": True, "custom_rooms": True, "clan_match_queue": True}
        self.sessions = {a: Session(a) for a in A + B}
        self.entered = []
        patches = {
            "match_settings": lambda: dict(self.settings),
            "_session_of": lambda a: self.sessions.get(a),
            "set_map": lambda m: None,
            "_apply_room_options": lambda *a, **k: None,
            "_note_room_settings": lambda *a, **k: None,
            "_room_entered": lambda s, room, start: self.entered.append(s.account_id) or [],
            "custom_room_users": lambda room: [],
            "_live_match": lambda launch: None,
            "map_fits_mode": lambda mode, m: True,
            "_log_event": lambda *a, **k: None,
        }
        for name, new in patches.items():
            saved = getattr(lf, name)
            setattr(lf, name, new)
            self.addCleanup(setattr, lf, name, saved)
        saved_start = lf._PUG_START[0]
        lf._PUG_START[0] = lambda aid: b""
        self.addCleanup(lf._PUG_START.__setitem__, 0, saved_start)

        def gone():
            for a in A + B:
                lf.custom_rooms.leave(a)
                lf._rooms.pop(7000000 + a, None)
                lf._match_mode.pop(7000000 + a, None)
        self.addCleanup(gone)

    def test_the_room(self):
        first = {"leader": A[0], "members": list(A), "clan": 10, "name": "Alpha", "at": 1.0}
        second = {"leader": B[0], "members": list(B), "clan": 20, "name": "Bravo", "at": 2.0}
        made = lf._clan_queue_room(first, second)
        room = lf.custom_rooms.get(made["id"])
        self.assertEqual(room["mode"], 59)
        self.assertIn(room["map"], cq.MAPS)
        self.assertEqual(room["max"], 10)
        self.assertEqual(room["master"], A[0])
        self.assertEqual(room["sub_type"], lf.custom_rooms.SUB_INVITED)
        self.assertEqual(sorted(room["members"]), sorted(A + B))
        self.assertEqual({room["teams"][a] for a in A}, {lf.custom_rooms.TEAM_EDEN})
        self.assertEqual({room["teams"][b] for b in B}, {lf.custom_rooms.TEAM_NAF})
        self.assertEqual(sorted(self.entered), sorted(A[1:] + B))
        self.assertEqual(room.get("bots"), 0)                                   # no bots in a Clan Match


if __name__ == "__main__":
    unittest.main()
