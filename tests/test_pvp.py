# SPDX-License-Identifier: AGPL-3.0-only
"""Two real players in Team Deathmatch: split teams, damage and kills."""

from pathlib import Path
import struct
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sightline_dev.testpaths import REPLAY_17 as _REPLAY_17  # noqa: E402

from ironsight_retail.protocol import Frame  # noqa: E402
from sightline_dev import login_flow, matchstate  # noqa: E402
try:  # the round thread off while this module drives SND by hand
    from quiet_pumps import setUpModule, tearDownModule  # noqa: E402,F401
except ImportError:
    from tests.quiet_pumps import setUpModule, tearDownModule  # noqa: E402,F401

REPLAY = Path(_REPLAY_17)
# A real hit from the official replays (shooter = second u32, target = first)
HIT = bytes.fromhex(
    "90eb01000030010000150065248cc407e5b4433a97c24489c436bfad74babd75bb313f634d"
    "743fe39f983ec0cdabbc030150f2cd4300c044404458ce")


class FakeSession:
    def __init__(self, launch_id, account_id):
        self.launch_id = launch_id
        self.account_id = account_id
        self.pushed = []
        self.push = self.pushed.append


def hit_from(shooter, target, n=0):
    """n > 0: a different shot (the last float's lowest byte; genuine hits never
    repeat byte for byte, and the server drops a repeat as the launcher's copy)"""
    b = bytearray(HIT)
    struct.pack_into("<II", b, 1, target, shooter)
    b[-4] ^= n & 0xFF
    return bytes(b)


@unittest.skipUnless(REPLAY.exists(), "needs the recorded replay")
class PvpTests(unittest.TestCase):
    def setUp(self):
        login_flow.REPLAY_PATH = str(REPLAY)
        matchstate.MATCH.players.clear()
        login_flow.bots._PLAYERS.clear()
        login_flow.bots._STATE["finished"] = False
        login_flow.bots._STATE["score"] = {0: 0, 1: 0}
        self.handler = login_flow.make_login_handler(None)
        self.a = FakeSession(b"A" * 16, 1)
        self.b = FakeSession(b"B" * 16, 2)
        for s in (self.a, self.b):
            login_flow._match_mode[s.launch_id] = 1      # Team Deathmatch
        self.out_a = list(self.handler(self.a, Frame(0, bytes.fromhex("770000000000000000010000000000"))))
        self.out_b = list(self.handler(self.b, Frame(0, bytes.fromhex("770000000000000000010000000000"))))
        self.pa = matchstate.MATCH.by_launch(self.a.launch_id)
        self.pb = matchstate.MATCH.by_launch(self.b.launch_id)

    def test_teams_split(self):
        self.assertEqual((self.pa.team, self.pb.team), (1, 0))
        self.assertEqual(self.out_b[0][23], 0)                   # B's own EnterGame: NAF
        add_b = next(p for p in self.a.pushed if p[0] == 0xAF)   # A sees B as NAF
        ent = struct.pack("<I", self.pb.entity)
        self.assertEqual(add_b[add_b.index(ent) + 4], 0)

    def test_pug_banned_weapon_does_nothing(self):
        """Nov 27 (PUG rules): in a PUG's match a banned weapon's hit does no damage; the user is told once."""
        b = bytearray(hit_from(self.pa.entity, self.pb.entity))
        struct.pack_into("<H", b, 9, 189)                             # M1014
        login_flow.bots._PLAYERS[self.pb.entity]["protected_until"] = 0
        hp = login_flow.bots._PLAYERS[self.pb.entity].get("hp")
        told = []
        with mock.patch.dict(login_flow.bots._STATE, {"pug_match": 7}), \
                mock.patch.object(login_flow, "_push_aid", lambda aid, msgs: told.append(aid)):
            login_flow._PUG_TOLD.clear()
            for n in range(3):
                b[-4] ^= n + 1
                self.assertTrue(login_flow.pvp_hit(self.a, bytes(b)))
        self.assertEqual(login_flow.bots._PLAYERS[self.pb.entity].get("hp"), hp)
        self.assertEqual(told, [1])
        self.assertFalse([p for p in self.b.pushed if p[0] == 0xBF and p[1:5] == struct.pack("<I", self.pb.entity)])
        with mock.patch.dict(login_flow.bots._STATE, {"pug_match": None}):
            self.assertFalse(login_flow.pug_banned_hit(self.pa, 189))      # not a PUG: as always
        with mock.patch.dict(login_flow.bots._STATE, {"pug_match": 7}):
            self.assertFalse(login_flow.pug_banned_hit(self.pa, 1))        # an allowed gun

    def test_damage_and_kill(self):
        self.a.pushed.clear(); self.b.pushed.clear()
        login_flow.bots._PLAYERS[self.pb.entity]["protected_until"] = 0
        hits = 0
        while not login_flow.bots._PLAYERS[self.pb.entity].get("dead") and hits < 20:
            self.assertTrue(login_flow.pvp_hit(self.a, hit_from(self.pa.entity, self.pb.entity)))
            hits += 1
        self.assertTrue(login_flow.bots._PLAYERS[self.pb.entity]["dead"])
        bf = [p for p in self.b.pushed if p[0] == 0xBF]
        self.assertEqual(len(bf), hits)
        self.assertEqual(struct.unpack_from("<I", bf[0], 1)[0], self.pb.entity)
        kills = [p for p in self.b.pushed if p[0] == 0xAE]
        self.assertEqual(len(kills), 1)
        self.assertEqual(login_flow.bots._STATE["score"][1], 1)

    def test_udp_hit_finds_shooter(self):
        # every UDP datagram comes with a new Session object (lanes.py); the
        # shooter must be found by the game launch id
        class UdpSession:
            def __init__(self, launch_id, account_id):
                self.launch_id, self.account_id = launch_id, account_id
        inner = hit_from(self.pa.entity, self.pb.entity)
        data = bytes(3) + bytes(8) + b"\x00" + struct.pack("<H", len(inner)) + inner + bytes(4)
        login_flow.bots._PLAYERS[self.pb.entity]["protected_until"] = 0
        hp = login_flow.bots._PLAYERS[self.pb.entity].get("hp", 100.0)
        self.b.pushed.clear()
        login_flow.udp_handler(UdpSession(self.a.launch_id, 1), data)
        self.assertLess(login_flow.bots._PLAYERS[self.pb.entity]["hp"], hp)
        self.assertTrue(any(p[0] == 0xBF for p in self.b.pushed))

    def test_no_gun_trades(self):
        """Oct 26, a player: two players killed each other at the same moment.
        A gun hit that comes in after its shooter died doesn't count (the
        official recordings: no such kill in 115,025); a grenade does."""
        class UdpSession:
            def __init__(self, launch_id, account_id):
                self.launch_id, self.account_id = launch_id, account_id

        def udp(sess, inner):
            data = bytes(3) + bytes(8) + b"\x00" + struct.pack("<H", len(inner)) + inner + bytes(4)
            login_flow.udp_handler(UdpSession(sess.launch_id, sess.account_id), data)

        for p in (self.pa, self.pb):
            login_flow.bots._PLAYERS[p.entity]["protected_until"] = 0
        n = 0
        while not login_flow.bots._PLAYERS[self.pb.entity].get("dead") and n < 20:
            udp(self.a, hit_from(self.pa.entity, self.pb.entity, n + 1))
            n += 1
        self.assertTrue(login_flow.bots._PLAYERS[self.pb.entity]["dead"])
        hp = login_flow.bots._PLAYERS[self.pa.entity]["hp"]
        self.a.pushed.clear()
        for k in range(20):                 # B's shots still on the way
            udp(self.b, hit_from(self.pb.entity, self.pa.entity, k + 1))
        self.assertEqual(login_flow.bots._PLAYERS[self.pa.entity]["hp"], hp)
        self.assertFalse(login_flow.bots._PLAYERS[self.pa.entity].get("dead"))
        self.assertFalse([p for p in self.a.pushed if p[0] in (0xBF, 0xAE)])
        # B's grenade, thrown before B died, still hurts
        grenade = bytearray(hit_from(self.pb.entity, self.pa.entity))
        struct.pack_into("<H", grenade, 9, 193)
        udp(self.b, bytes(grenade))
        self.assertLess(login_flow.bots._PLAYERS[self.pa.entity]["hp"], hp)

    def test_udp_counter_per_recipient(self):
        # B's own echoes and A's relayed movement share one rising counter
        sent = []

        class Lane:
            def push(self, launch_id, datagram):
                sent.append((launch_id, datagram))
        old = getattr(login_flow.lanes, "ACTIVE_UDP_LANE", None)
        login_flow.lanes.ACTIVE_UDP_LANE = Lane()
        try:
            class U:
                def __init__(self, l):
                    self.launch_id, self.account_id = l, 0
            move = bytes.fromhex("8401020000000008000000000000000000000000000000000000000000000000")

            def dgram(inner):
                return bytes(3) + bytes(8) + b"\x00" + struct.pack("<H", len(inner)) + inner + bytes(4)
            counters = []
            for i in range(3):
                for r in login_flow.udp_handler(U(self.b.launch_id), dgram(move)):
                    counters.append(struct.unpack_from("<I", r, len(r) - 4)[0])
                login_flow.udp_handler(U(self.a.launch_id), dgram(move))
                counters += [struct.unpack_from("<I", d, len(d) - 4)[0]
                             for l, d in sent if l == self.b.launch_id]
                sent.clear()
            self.assertEqual(len(counters), len(set(counters)))      # never the same value twice
        finally:
            login_flow.lanes.ACTIVE_UDP_LANE = old

    def test_same_account_rejoin_replaces_old_player(self):
        c = FakeSession(b"C" * 16, 2)                       # B's account from a new game launch
        login_flow._match_mode[c.launch_id] = 1
        list(self.handler(c, Frame(0, bytes.fromhex("770000000000000000010000000000"))))
        accounts = [p.account_id for p in matchstate.MATCH.players.values()]
        self.assertEqual(sorted(accounts), [1, 2])
        self.assertTrue(any(p[:5] == b"\xb0" + struct.pack("<I", 2) for p in self.a.pushed))

    def test_exit_game_takes_the_player_out_of_the_match(self):
        # Oct 25: players back in the lobby kept getting the match's traffic
        # and crashed when they started a room
        self.a.pushed.clear(); self.b.pushed.clear()
        login_flow._finished.add(self.b.launch_id)
        login_flow.exit_game(self.b)
        self.assertIsNone(matchstate.MATCH.by_launch(self.b.launch_id))
        self.assertIn(b"\xb0" + struct.pack("<I", 2), self.a.pushed)
        self.b.pushed.clear()
        login_flow._broadcast([b"\x85" + struct.pack("<I", self.pa.entity) + bytes(6)])
        self.assertEqual(self.b.pushed, [])
        login_flow._finished.discard(self.b.launch_id)

    def test_mines_go_when_their_owner_respawns(self):
        g = login_flow.bots._GRENADES
        g[0x7A01] = {"thrower": self.pb.entity, "weapon": 225, "placed": True}
        g[0x7A02] = {"thrower": self.pa.entity, "weapon": 224, "placed": True}
        self.addCleanup(g.pop, 0x7A01, None)
        self.addCleanup(g.pop, 0x7A02, None)
        self.a.pushed.clear()
        login_flow._respawn_everywhere(self.pb.entity)
        self.assertIn(b"\xb8" + struct.pack("<IBf", 0x7A01, 0, 10.0), self.a.pushed)
        self.assertNotIn(0x7A01, g)
        self.assertIn(0x7A02, g)                                   # A's stays

    def test_a_crawler_out_goes_off_where_it_is_when_its_owner_respawns(self):
        """Nov 4, a player: a Crawler out when they died blew up under them after
        the respawn; it goes off where it was, for everyone, before the bd."""
        d = login_flow.drones
        with d._lock:
            d._OBJ[0x7B01] = {"owner": self.pb.entity, "drone": 20, "called": True,
                              "last12": struct.pack("<3h3h", 50, 60, 70, 0, 0, 0)}
        self.addCleanup(d._OBJ.pop, 0x7B01, None)
        self.a.pushed.clear()
        login_flow._respawn_everywhere(self.pb.entity)
        ops = [m[:1] for m in self.a.pushed]
        self.assertIn(b"\x99\x01" + struct.pack("<III", 0x7B01, 1, 0), [m[:14] for m in self.a.pushed])
        boom = next(i for i, m in enumerate(self.a.pushed) if m[:5] == b"\x8f" + struct.pack("<I", 0x7B01))
        self.assertEqual(struct.unpack_from("<3f", self.a.pushed[boom], 5), (50.0, 60.0, 70.0))
        self.assertLess(boom, ops.index(b"\xbd"))
        self.assertNotIn(0x7B01, d._OBJ)

    def test_silent_player_dropped(self):
        login_flow._round_clock[self.b.launch_id] = 0.0
        login_flow._udp_seen[self.b.launch_id] = 100.0
        login_flow._reap_silent(now=100.0 + login_flow.SILENT_SECONDS + 1)
        self.assertIsNone(matchstate.MATCH.by_launch(self.b.launch_id))
        self.assertIsNotNone(matchstate.MATCH.by_launch(self.a.launch_id))

    def test_silent_player_is_told_once(self):
        """Oct 28, a player: their game's match traffic stopped a second
        after joining; the server now tells the player (once per silence)."""
        login_flow._round_clock[self.b.launch_id] = 0.0
        login_flow._udp_seen[self.b.launch_id] = 100.0
        login_flow._udp_warned.pop(self.b.launch_id, None)
        self.addCleanup(login_flow._udp_warned.pop, self.b.launch_id, None)
        self.b.pushed.clear()
        login_flow._reap_silent(now=105.0)                              # 5 s: nothing yet
        self.assertEqual(self.b.pushed, [])
        login_flow._reap_silent(now=100.0 + login_flow.UDP_WARN_SECONDS + 1)
        lines = [m for m in self.b.pushed if m[:1] == b"\x2b"]
        told = len(lines)                     # one message, in as many chat lines as it needs
        self.assertEqual(told, len(login_flow._split_chat_text(login_flow.UDP_SILENT_LINE)))
        self.assertIn("match traffic".encode("utf-16-le"), b"".join(lines))
        login_flow._reap_silent(now=100.0 + login_flow.UDP_WARN_SECONDS + 5)
        self.assertEqual(len([m for m in self.b.pushed if m[:1] == b"\x2b"]), told)   # once
        self.assertIsNotNone(matchstate.MATCH.by_launch(self.b.launch_id))        # still in
        login_flow._udp_seen[self.b.launch_id] = 200.0                            # traffic again, then a new silence
        login_flow._reap_silent(now=200.0 + login_flow.UDP_WARN_SECONDS + 1)
        self.assertEqual(len([m for m in self.b.pushed if m[:1] == b"\x2b"]), 2 * told)

    def test_never_heard_player_is_sent_back(self):
        """m48 (Oct 29): in the first match of each launch their
        game's match traffic never reached the server at all. Sent back to
        the lobby after UDP_NEVER_SECONDS, with a line to join again."""
        L = self.b.launch_id
        self.addCleanup(login_flow._udp_never_out.discard, L)
        self.addCleanup(login_flow._finished.discard, L)
        login_flow._entered_at[L] = 1000.0
        login_flow._udp_seen.pop(L, None)
        login_flow._udp_seen[self.a.launch_id] = 1020.0
        self.b.pushed.clear()
        login_flow._reap_silent(now=1000.0 + 10)
        self.assertIsNotNone(matchstate.MATCH.by_launch(L))                       # loading still
        login_flow._reap_silent(now=1000.0 + login_flow.UDP_NEVER_SECONDS + 1)
        self.assertIsNone(matchstate.MATCH.by_launch(L))
        self.assertIn(L, login_flow._finished)
        self.assertTrue(any(m[:1] == b"\x51" for m in self.b.pushed))   # FinishGame: results, then the lobby
        self.assertIsNotNone(matchstate.MATCH.by_launch(self.a.launch_id))       # A has traffic: stays

    def test_heard_since_entering_stays(self):
        L = self.b.launch_id
        login_flow._entered_at[L] = 1000.0
        login_flow._udp_seen[L] = 1003.0                    # its first datagram, 3 s in
        login_flow._udp_seen[self.a.launch_id] = 1020.0
        login_flow._reap_silent(now=1000.0 + login_flow.UDP_NEVER_SECONDS + 1)
        self.assertIsNotNone(matchstate.MATCH.by_launch(L))

    def test_old_traffic_from_an_earlier_match_does_not_count(self):
        L = self.b.launch_id
        self.addCleanup(login_flow._udp_never_out.discard, L)
        self.addCleanup(login_flow._finished.discard, L)
        login_flow._udp_seen[L] = 900.0                     # the launch's last match
        login_flow._entered_at[L] = 1000.0                  # entered this one, then nothing
        login_flow._udp_seen[self.a.launch_id] = 1020.0
        login_flow._reap_silent(now=1000.0 + login_flow.UDP_NEVER_SECONDS + 1)
        self.assertIsNone(matchstate.MATCH.by_launch(L))

    def test_results_list_everyone(self):
        e1 = login_flow.finish_game_result_for(1, "A")
        pids = {struct.unpack_from("<I", e1, 6)[0]}
        self.assertGreater(len(e1), 6 + 160)                      # more than one record (145 bytes each here; the
        #                                                           bots' come on top when an earlier test left bots on)
        self.assertIn(struct.pack("<I", 2), e1)                   # B is listed

    def test_leave_echo_repeats_until_exit(self):
        import time as _t
        old = login_flow.LEAVE_ECHO_EVERY
        login_flow.LEAVE_ECHO_EVERY = 0.05
        try:
            self.a.pushed.clear()
            out = list(self.handler(self.a, Frame(0, b"\x83")))
            self.assertEqual(out, [b"\x83"])
            _t.sleep(0.3)
            self.assertGreaterEqual(self.a.pushed.count(b"\x83"), 2)     # AFK case: echoed again
            list(self.handler(self.a, Frame(0, b"\x52")))
            _t.sleep(0.15)
            n = self.a.pushed.count(b"\x83")
            _t.sleep(0.3)
            self.assertEqual(self.a.pushed.count(b"\x83"), n)            # stops after ExitGame
        finally:
            login_flow.LEAVE_ECHO_EVERY = old

    def test_no_friendly_fire(self):
        self.pb.team = 1
        login_flow.bots._PLAYERS[self.pb.entity]["team"] = 1
        hp = login_flow.bots._PLAYERS[self.pb.entity].get("hp", 100.0)
        self.assertTrue(login_flow.pvp_hit(self.a, hit_from(self.pa.entity, self.pb.entity)))
        self.assertEqual(login_flow.bots._PLAYERS[self.pb.entity].get("hp", 100.0), hp)

    def test_respawn_goes_out_per_player(self):
        self.a.pushed.clear(); self.b.pushed.clear()
        login_flow._respawn_everywhere(self.pb.entity)
        self.assertEqual(self.b.pushed[0][0], 0x8D)
        self.assertEqual(self.a.pushed[0][0], 0xBD)
        self.assertEqual(self.a.pushed[0][10], 0)               # B's block: team NAF


    def _throw(self, thrower):
        body = struct.pack("<3f", 0.0, 150.0, 0.0) + bytes(12) + struct.pack("<3f", 0.0, 0.0, 1.0) + bytes(16)
        login_flow.bots.on_throw(b"\x9b\x00" + struct.pack("<IH", thrower, 220) + body + struct.pack("<I", 2000),
                                 lambda msgs: None)
        return max(login_flow.bots._GRENADES)

    def _place(self, entity, pos):
        p = login_flow.bots._PLAYERS.setdefault(entity, {"hp": 100.0})
        p.update(pos=list(pos), protected_until=0, dead=False, hp=100.0)

    def test_grenade_hurts_the_other_team_and_the_thrower(self):
        # Oct 23 (the owner); official: the
        # thrower's own Attack bf from themselves with the grenade
        login_flow.bots.set_walkgrid(None)
        self._place(self.pa.entity, (0, 0, 450))      # thrower, 4.5 m from the blast
        self._place(self.pb.entity, (0, 0, 300))      # enemy 3 m away
        self.a.pushed.clear(); self.b.pushed.clear()
        obj = self._throw(self.pa.entity)
        login_flow.bots.explode_at(obj, (0, 0, 0), login_flow._broadcast)
        self.assertLess(login_flow.bots._PLAYERS[self.pa.entity]["hp"], 100.0)
        self.assertLess(login_flow.bots._PLAYERS[self.pb.entity]["hp"], 100.0)
        bf = [p for p in self.b.pushed if p[0] == 0xBF]
        targets = {struct.unpack_from("<I", m, 1)[0]: struct.unpack_from("<I", m, 14)[0] for m in bf}
        self.assertEqual(targets, {self.pb.entity: self.pa.entity, self.pa.entity: self.pa.entity})
        self.assertEqual({struct.unpack_from("<H", m, 18)[0] for m in bf}, {220})

    def test_incendiary_burns_players_and_the_thrower(self):
        # Oct 26 replays: 4,465 fire hits every ~270 ms, 611 of them on the
        # thrower; ours did no fire damage
        bots = login_flow.bots
        bots.set_walkgrid(None)
        self._place(self.pa.entity, (0, 0, 350))      # thrower, 3.5 m from the fire
        self._place(self.pb.entity, (0, 0, 100))      # enemy 1 m away
        body = struct.pack("<3f", 0.0, 150.0, 0.0) + bytes(12) + struct.pack("<3f", 0.0, 0.0, 1.0) + bytes(16)
        bots.on_throw(b"\x9b\x00" + struct.pack("<IH", self.pa.entity, 236) + body + struct.pack("<I", 7000),
                      lambda msgs: None)
        obj = max(bots._FIRES)
        self.assertTrue(bots.ignite_fire(obj, (0, 0, 0), login_flow._broadcast))
        bots._fire_tick(obj, login_flow._broadcast)
        bots._fire_tick(obj, login_flow._broadcast)
        # (both play Loadout 1, whose default perks include Blast Proof:
        # fire x 0.67, as official for players carrying it)
        self.assertAlmostEqual(bots._PLAYERS[self.pb.entity]["hp"], 100 - 2 * 12 * 0.67)
        self.assertAlmostEqual(bots._PLAYERS[self.pa.entity]["hp"], 100 - 2 * 8 * 0.67)
        bf = [p for p in self.b.pushed if p[0] == 0xBF]
        self.assertEqual({struct.unpack_from("<H", m, 18)[0] for m in bf}, {236})
        bots._FIRES.pop(obj, None)

    def test_blast_proof_takes_a_third_off(self):
        # skill_info 81 blast_proof: explode_damage x 0.67 (official: every
        # blast type, the players carrying it)
        from unittest import mock
        bots = login_flow.bots
        bots.set_walkgrid(None)
        self._place(self.pa.entity, (0, 0, -5000))
        self._place(self.pb.entity, (0, 0, 600))       # 6 m from a frag: 33, or 22.11
        obj = self._throw(self.pa.entity)
        with mock.patch.object(login_flow, "_perks_of",
                               side_effect=lambda aid: [81] if aid == self.pb.account_id else []):
            bots.explode_at(obj, (0, 0, 0), login_flow._broadcast)
        self.assertAlmostEqual(bots._PLAYERS[self.pb.entity]["hp"], 100.0 - 33 * 0.67)

    def test_own_grenade_death_scores_nothing(self):
        login_flow.bots.set_walkgrid(None)
        self._place(self.pa.entity, (0, 0, 50))
        self._place(self.pb.entity, (0, 0, -3000))
        login_flow.bots.explode_at(self._throw(self.pa.entity), (0, 0, 0), login_flow._broadcast)
        self.assertTrue(login_flow.bots._PLAYERS[self.pa.entity]["dead"])
        self.assertEqual(login_flow.bots._STATE["score"], {0: 0, 1: 0})

    def _barrel_hits(self, key, shooter, at, n):
        hit = (b"\x9d" + struct.pack("<I", shooter) + key + struct.pack("<H", 5)
               + struct.pack("<3f", *at) + bytes(24))
        out = []
        for _ in range(n):
            out += login_flow.static_hit(hit)
        return out

    def test_barrel_blows_up_like_a_grenade(self):
        # Oct 23 (a player): shooting Island's red drums hurt nobody
        login_flow.bots.set_walkgrid(None)
        login_flow._MAP_OVERRIDE["map"] = 1014
        login_flow._STATIC.clear()
        try:
            key = bytes.fromhex("00000000473e1751")
            self._place(self.pa.entity, (0, 0, 750))       # the shooter, 7.5 m away
            self._place(self.pb.entity, (0, 0, 200))       # an enemy next to it
            out = self._barrel_hits(key, self.pa.entity, (0, 0, 0), 3)
            self.assertFalse([m for m in out if m[0] == 0xBF])          # not yet
            out = self._barrel_hits(key, self.pa.entity, (0, 0, 0), 1)
            self.assertTrue(login_flow.bots._PLAYERS[self.pb.entity]["dead"])
            self.assertLess(login_flow.bots._PLAYERS[self.pa.entity]["hp"], 100.0)
            self.assertFalse(login_flow.bots._PLAYERS[self.pa.entity].get("dead"))
            self.assertEqual(login_flow.bots._STATE["score"][self.pa.team], 1)
            self.assertEqual(self._barrel_hits(key, self.pa.entity, (0, 0, 0), 1), [])   # gone
        finally:
            login_flow._MAP_OVERRIDE.pop("map", None)

    def test_a_barrel_blast_sees_past_its_own_drum(self):
        """Nov 13, a player: a barrel next to a player hurt nobody. The wall check went through the
        drum itself; now it starts above the drum and nothing is cover
        within 2.5 m."""
        from unittest import mock
        login_flow.bots.set_walkgrid(None)
        login_flow._MAP_OVERRIDE["map"] = 1014
        login_flow._STATIC.clear()
        starts = []

        def walls(a, b, rise=0.0, heights=()):
            starts.append((tuple(round(v) for v in a), rise))
            return False                                    # everything counts as a wall here
        try:
            key = bytes.fromhex("00000000473e1751")
            cx, cy, cz = login_flow.BARREL_POS["1014"][key]
            self._place(self.pa.entity, (cx, cy, cz + 600))     # the shooter, 6 m off: behind "walls"
            self._place(self.pb.entity, (cx + 150, cy, cz))     # an enemy touching the drum
            with mock.patch.object(login_flow.bots, "line_of_sight", walls):
                self._barrel_hits(key, self.pa.entity, (cx, cy + 50, cz + 40), 4)
            self.assertTrue(login_flow.bots._PLAYERS[self.pb.entity]["dead"])     # no cover at 1.5 m
            self.assertEqual(login_flow.bots._PLAYERS[self.pa.entity]["hp"], 100.0)
            self.assertIn(((round(cx), round(cy + login_flow.BARREL_LOS_RISE), round(cz)), 0.0), starts)
        finally:
            login_flow._MAP_OVERRIDE.pop("map", None)

    def test_barrel_blast_is_at_the_drum_not_the_shooter(self):
        """Oct 24 (a player): the blast was put at the shooter's eyes (the
        shot's "from" point), so a barrel shot from 20 m killed the shooter."""
        login_flow.bots.set_walkgrid(None)
        login_flow._MAP_OVERRIDE["map"] = 1014
        login_flow._STATIC.clear()
        try:
            key = bytes.fromhex("00000000473e1751")
            self._place(self.pa.entity, (0, 0, 2000))      # the shooter, 20 m from the drum
            self._place(self.pb.entity, (100, 0, 0))       # an enemy by the drum
            shot = struct.pack("<3f", 0.0, 150.0, 2000.0) + struct.pack("<3f", 0.0, -0.0749, -0.9972) + struct.pack("<f", 2005.6)
            hit = b"\x9d" + struct.pack("<I", self.pa.entity) + key + struct.pack("<H", 5) + shot + bytes(13)
            out = []
            for _ in range(4):
                out += login_flow.static_hit(hit)
            self.assertTrue(login_flow.bots._PLAYERS[self.pb.entity]["dead"])
            self.assertEqual(login_flow.bots._PLAYERS[self.pa.entity]["hp"], 100.0)   # far away: unhurt
            at = login_flow.static_hit_point(hit)
            self.assertLess(abs(at[2]), 5.0)
            self.assertLess(abs(at[1]), 5.0)
        finally:
            login_flow._MAP_OVERRIDE.pop("map", None)

    def test_a_barrel_kill_names_the_gun_with_the_explosion_flag(self):
        """Nov 10, a player: "Player [Gun Used] [Explosion Icon]
        Enemy Killed" (barrel_kill_shows_gun; off: the blast's 0xffff)."""
        login_flow.bots.set_walkgrid(None)
        login_flow._MAP_OVERRIDE["map"] = 1014
        saved = login_flow.match_settings
        try:
            for on, weapon in ((True, 5), (False, 0xFFFF)):
                login_flow._STATIC.clear()
                login_flow.bots._PLAYERS[self.pb.entity]["dead"] = False
                login_flow.bots._PLAYERS[self.pb.entity]["hp"] = 100.0
                login_flow.match_settings = lambda on=on: dict(saved(), barrel_kill_shows_gun=on)
                key = bytes.fromhex("00000000473e1751")
                self._place(self.pa.entity, (0, 0, 2000))
                self._place(self.pb.entity, (100, 0, 0))
                shot = (struct.pack("<3f", 0.0, 150.0, 2000.0) + struct.pack("<3f", 0.0, -0.0749, -0.9972)
                        + struct.pack("<f", 2005.6))
                hit = b"\x9d" + struct.pack("<I", self.pa.entity) + key + struct.pack("<H", 5) + shot + bytes(13)
                sent = []
                orig_push = login_flow._push_tcp
                login_flow._push_tcp = lambda p, msgs: sent.extend(msgs)
                try:
                    out = []
                    for _ in range(4):
                        out += login_flow.static_hit(hit)
                finally:
                    login_flow._push_tcp = orig_push
                kills = [m for m in out + sent if m[:2] == b"\xae\x00"
                         and struct.unpack_from("<I", m, 6)[0] == self.pb.entity]
                self.assertTrue(kills, on)
                self.assertEqual(struct.unpack_from("<H", kills[0], 10)[0], weapon)
                self.assertTrue(struct.unpack_from("<I", kills[0], 14)[0] & 0x08)
            self.assertFalse(login_flow.bots._STATE.get("kill_flags_extra"))     # put back
        finally:
            login_flow.match_settings = saved
            login_flow._MAP_OVERRIDE.pop("map", None)

    def test_barrels_are_whole_again_next_round(self):
        login_flow.bots.set_walkgrid(None)
        login_flow._MAP_OVERRIDE["map"] = 1014
        login_flow._STATIC.clear()
        try:
            key = bytes.fromhex("00000040473e1751")
            self._place(self.pa.entity, (0, 0, 3000))
            self._place(self.pb.entity, (0, 0, 3000))
            self._barrel_hits(key, self.pa.entity, (0, 0, 0), 4)
            self.assertEqual(self._barrel_hits(key, self.pa.entity, (0, 0, 0), 1), [])
            login_flow.reset_breakables()
            self.assertTrue(self._barrel_hits(key, self.pa.entity, (0, 0, 0), 1))
        finally:
            login_flow._MAP_OVERRIDE.pop("map", None)

    def test_a_car_blows_up_like_a_barrel(self):
        """Oct 26, two players: a destroyed car hurt nobody (official:
        its blast, weapon ffff from the shooter, the barrels' falloff)."""
        login_flow.bots.set_walkgrid(None)
        login_flow._MAP_OVERRIDE["map"] = 1016
        login_flow._STATIC.clear()
        try:
            car = bytes.fromhex("000000df3649c460")            # 1000 HP
            self._place(self.pa.entity, (0, 0, 2000))          # the shooter, 20 m away
            self._place(self.pb.entity, (0, 0, 200))           # an enemy by the car
            with mock.patch.object(login_flow.bots, "line_of_sight", return_value=True):   # not Iron Works' walls
                out = self._barrel_hits(car, self.pa.entity, (0, 0, 0), 30)
                self.assertFalse([m for m in out if m[0] == 0xBF])      # still standing
                self.assertFalse(login_flow.bots._PLAYERS[self.pb.entity].get("dead"))
                self._barrel_hits(car, self.pa.entity, (0, 0, 0), 5)
            self.assertTrue(login_flow.bots._PLAYERS[self.pb.entity]["dead"])
            self.assertEqual(login_flow.bots._PLAYERS[self.pa.entity]["hp"], 100.0)
        finally:
            login_flow._MAP_OVERRIDE.pop("map", None)

    def test_car_blasts_can_be_turned_off(self):
        login_flow.bots.set_walkgrid(None)
        login_flow._MAP_OVERRIDE["map"] = 1016
        login_flow._STATIC.clear()
        try:
            with mock.patch.object(login_flow, "match_settings", return_value={"car_blasts": False}):
                self.assertFalse(login_flow.explodes(bytes.fromhex("000000df3649c460")))
            self.assertTrue(login_flow.explodes(bytes.fromhex("000000df3649c460")))
            self.assertFalse(login_flow.explodes(bytes.fromhex("0000001234567851")))   # glass
        finally:
            login_flow._MAP_OVERRIDE.pop("map", None)

    def test_other_breakables_dont_explode(self):
        login_flow.bots.set_walkgrid(None)
        login_flow._MAP_OVERRIDE["map"] = 1014
        login_flow._STATIC.clear()
        try:
            self._place(self.pb.entity, (0, 0, 100))
            out = self._barrel_hits(bytes.fromhex("00000040483e1751"), self.pa.entity, (0, 0, 0), 6)
            self.assertFalse([m for m in out if m[0] == 0xBF])
            self.assertEqual(login_flow.bots._PLAYERS[self.pb.entity]["hp"], 100.0)
        finally:
            login_flow._MAP_OVERRIDE.pop("map", None)

    def test_grenade_kill_counts_for_the_thrower(self):
        login_flow.bots.set_walkgrid(None)
        self._place(self.pa.entity, (0, 0, -2000))
        self._place(self.pb.entity, (0, 0, 50))       # on top of it: 150 damage
        self.b.pushed.clear()
        login_flow.bots.explode_at(self._throw(self.pa.entity), (0, 0, 0), login_flow._broadcast)
        self.assertTrue(login_flow.bots._PLAYERS[self.pb.entity]["dead"])
        kill = next(p for p in self.b.pushed if p[0] == 0xAE)
        self.assertEqual(struct.unpack_from("<IIH", kill, 2), (self.pa.entity, self.pb.entity, 220))
        self.assertEqual(login_flow.bots._STATE["score"][self.pa.team], 1)

    def test_grenade_no_friendly_fire(self):
        login_flow.bots.set_walkgrid(None)
        self.pb.team = self.pa.team
        login_flow.bots._PLAYERS.setdefault(self.pb.entity, {})["team"] = self.pa.team
        self._place(self.pb.entity, (0, 0, 50))
        login_flow.bots.explode_at(self._throw(self.pa.entity), (0, 0, 0), login_flow._broadcast)
        self.assertEqual(login_flow.bots._PLAYERS[self.pb.entity]["hp"], 100.0)

@unittest.skipUnless(REPLAY.exists(), "needs the recorded replay")
class FreeForAllTeam(unittest.TestCase):
    """Oct 30 (a player): a second player in Free For All was on team 3,
    and their own Tab left them out. Official: everyone on team 2."""

    def setUp(self):
        login_flow.REPLAY_PATH = str(REPLAY)
        matchstate.MATCH.players.clear()
        login_flow.bots._PLAYERS.clear()
        login_flow.bots._STATE["finished"] = False
        for t in (login_flow._round_clock, login_flow._round_started):
            t.clear()
        login_flow._finished.clear()
        self.handler = login_flow.make_login_handler(None)
        self.a = FakeSession(b"A" * 16, 1)
        self.b = FakeSession(b"B" * 16, 2)
        for s in (self.a, self.b):
            login_flow._match_mode[s.launch_id] = 2
        self.addCleanup(lambda: login_flow.bots._STATE.update(ffa=False))

    def test_everyone_on_team_2(self):
        out_a = list(self.handler(self.a, Frame(0, bytes.fromhex("770000000000000000010000000000"))))
        out_b = list(self.handler(self.b, Frame(0, bytes.fromhex("770000000000000000010000000000"))))
        self.assertEqual(next(p for p in out_a if p[0] == 0x77)[23], 2)
        self.assertEqual(next(p for p in out_b if p[0] == 0x77)[23], 2)      # the second player too
        pb = matchstate.MATCH.by_launch(self.b.launch_id)
        add_b = next(p for p in self.a.pushed if p[0] == 0xAF)
        ent = struct.pack("<I", pb.entity)
        self.assertEqual(add_b[add_b.index(ent) + 4], 2)
        bots = login_flow.bots
        for ent, b in bots._STATE["bots"].items():                          # and every bot
            self.assertEqual(b["af"][b["ent_at"] + 4], 2, hex(ent))
            self.assertEqual(b["block"][0], 2)


@unittest.skipUnless(REPLAY.exists(), "needs the recorded replay")
class JoinInProgress(unittest.TestCase):
    """B joins while A is already playing: the bots, score and clock stay."""

    def setUp(self):
        login_flow.REPLAY_PATH = str(REPLAY)
        login_flow.bots.BOTS_ENABLED = True
        matchstate.MATCH.players.clear()
        login_flow.bots._PLAYERS.clear()
        login_flow.bots._STATE["finished"] = False
        for t in (login_flow._round_clock, login_flow._round_started):
            t.clear()
        login_flow._finished.clear()
        self.handler = login_flow.make_login_handler(None)
        self.a = FakeSession(b"A" * 16, 1)
        self.b = FakeSession(b"B" * 16, 2)
        for s in (self.a, self.b):
            login_flow._match_mode[s.launch_id] = 1
        list(self.handler(self.a, Frame(0, bytes.fromhex("770000000000000000010000000000"))))
        list(self.handler(self.a, Frame(0, bytes.fromhex("85071404000000"))))   # A's round is live

    def test_bots_and_score_kept(self):
        bots = login_flow.bots
        before = sorted(bots._STATE["bots"])
        bots._STATE["score"][1] = 7
        victim = before[0]
        bots._STATE["bots"][victim]["hp"] = 0
        new = bots.resurrect(victim)                      # a bot respawned under a new entity
        new_ent = struct.unpack_from("<I", new[0], 6)[0]
        login_flow._round_clock[self.a.launch_id] -= 60   # A has played a minute
        out_b = list(self.handler(self.b, Frame(0, bytes.fromhex("770000000000000000010000000000"))))
        self.assertEqual(bots._STATE["score"][1], 7)
        self.assertIn(new_ent, bots._STATE["bots"])
        afs = [p for p in out_b if p[0] == 0xAF]
        self.assertTrue(any(struct.pack("<I", new_ent) in p for p in afs))   # B sees it under its new id
        start_b = list(self.handler(self.b, Frame(0, bytes.fromhex("85071404000000"))))
        info = next(p for p in start_b if p[0] == 0xD0)
        self.assertGreaterEqual(struct.unpack_from("<i", info, 6)[0], 59000)    # shared clock
        self.assertEqual(login_flow._round_clock[self.b.launch_id], login_flow._round_clock[self.a.launch_id])

    def test_another_mode_joins_the_running_match_as_it_is(self):
        """Oct 25: a custom room's Free For All started during a
        TDM. Its opening set the bots up again under their first ids, wiped
        the stats and turned the shared state to FFA; the TDM players' games
        got kills of bots they had removed and crashed (five of them)."""
        bots = login_flow.bots
        victim = sorted(bots._STATE["bots"])[0]
        bots._STATE["bots"][victim]["hp"] = 0
        new_ent = struct.unpack_from("<I", bots.resurrect(victim)[0], 6)[0]
        bots._STATE["score"][1] = 9
        login_flow._match_mode[self.b.launch_id] = 2          # the room's FFA
        out_b = list(self.handler(self.b, Frame(0, bytes.fromhex("770000000000000000010000000000"))))
        enter = next(p for p in out_b if p[0] == 0x77)
        self.assertEqual(enter[11], 1)                        # B plays the running TDM
        self.assertEqual(login_flow._match_mode[self.b.launch_id], 1)
        self.assertFalse(bots._STATE.get("ffa"))
        self.assertEqual(bots._STATE["score"][1], 9)          # nothing wiped
        self.assertIn(new_ent, bots._STATE["bots"])
        self.assertNotIn(victim, bots._STATE["bots"])          # no bot back under its old id
        p_b = matchstate.MATCH.by_launch(self.b.launch_id)
        self.assertLess(login_flow.player_team(p_b), login_flow.FFA_FIRST_TEAM)


if __name__ == "__main__":
    unittest.main()


@unittest.skipUnless(REPLAY.exists(), "needs the recorded replay")
class RejoinRespawn(unittest.TestCase):
    """Oct 25 (players): a player joining a match under
    way took the slot of someone who had respawned in it, so its entity id
    was one the match had renamed already. The first death then followed the
    old rename to a character that no longer existed: no respawn, ever, and
    the game stayed on the spectator view of a teammate."""

    def setUp(self):
        login_flow.REPLAY_PATH = str(REPLAY)
        login_flow.bots.BOTS_ENABLED = True
        login_flow.bots.RESPAWN = True
        matchstate.MATCH.players.clear()
        login_flow.bots._PLAYERS.clear()
        login_flow.bots._STATE["finished"] = False
        for t in (login_flow._round_clock, login_flow._round_started):
            t.clear()
        login_flow._finished.clear()
        self.handler = login_flow.make_login_handler(None)
        self.a = FakeSession(b"A" * 16, 1)
        login_flow._match_mode[self.a.launch_id] = 1
        list(self.handler(self.a, Frame(0, bytes.fromhex("770000000000000000010000000000"))))
        list(self.handler(self.a, Frame(0, bytes.fromhex("85071404000000"))))
        self.c = FakeSession(b"C" * 16, 3)                  # someone who stays: the match goes on
        login_flow._match_mode[self.c.launch_id] = 1
        list(self.handler(self.c, Frame(0, bytes.fromhex("770000000000000000010000000000"))))
        list(self.handler(self.c, Frame(0, bytes.fromhex("85071404000000"))))

    def _die_and_ask(self, session):
        bots = login_flow.bots
        me = matchstate.MATCH.by_launch(session.launch_id)
        bot = sorted(bots._STATE["bots"])[0]
        bots._PLAYERS[me.entity].update(protected_until=0, dead=False, hp=100.0)
        with bots._STATE["lock"]:
            _broadcast = login_flow.damage_real_player(me, bot, 0, 1, 1000.0, lambda shown: b"\xbf")
        self.assertTrue(bots._PLAYERS[me.entity]["dead"])
        bots._PLAYERS[me.entity]["dead_at"] -= 10          # respawn_delay has passed
        session.pushed.clear()
        login_flow.respawn_request(session, b"\x8d\x00")
        return [p for p in session.pushed if p[:1] == b"\x8d"]

    def test_a_player_in_a_renamed_slot_respawns(self):
        first = matchstate.MATCH.by_launch(self.a.launch_id).entity
        self.assertTrue(self._die_and_ask(self.a))          # A respawns: a new id, the slot's id renamed
        login_flow._drop_player(matchstate.MATCH.by_launch(self.a.launch_id))
        b = FakeSession(b"B" * 16, 2)                       # B takes A's slot
        login_flow._match_mode[b.launch_id] = 1
        list(self.handler(b, Frame(0, bytes.fromhex("770000000000000000010000000000"))))
        list(self.handler(b, Frame(0, bytes.fromhex("85071404000000"))))
        # Nov 15: not A's slot id any more, a new one (bots.fresh_join_entity)
        self.assertNotEqual(matchstate.MATCH.by_launch(b.launch_id).entity, first)
        self.assertTrue(self._die_and_ask(b))

    def test_a_player_in_a_renamed_slot_respawns_with_the_slots_id(self):
        # "fresh_join_entity" off: B gets the slot's id, claim_entity frees it
        real = login_flow.match_settings

        def settings():
            s = dict(real())
            s["fresh_join_entity"] = False
            return s
        first = matchstate.MATCH.by_launch(self.a.launch_id).entity
        self.assertTrue(self._die_and_ask(self.a))
        login_flow._drop_player(matchstate.MATCH.by_launch(self.a.launch_id))
        b = FakeSession(b"B" * 16, 2)
        login_flow._match_mode[b.launch_id] = 1
        with mock.patch.object(login_flow, "match_settings", settings):
            list(self.handler(b, Frame(0, bytes.fromhex("770000000000000000010000000000"))))
            list(self.handler(b, Frame(0, bytes.fromhex("85071404000000"))))
            self.assertEqual(matchstate.MATCH.by_launch(b.launch_id).entity, first)
            self.assertTrue(self._die_and_ask(b))

    def test_the_same_launch_back_in_the_match_respawns(self):
        self.assertTrue(self._die_and_ask(self.a))
        list(self.handler(self.a, Frame(0, bytes.fromhex("770000000000000000010000000000"))))
        list(self.handler(self.a, Frame(0, bytes.fromhex("85071404000000"))))
        self.assertTrue(self._die_and_ask(self.a))


@unittest.skipUnless(REPLAY.exists(), "needs the recorded replay")
class SndJoinInProgress(unittest.TestCase):
    """A second player joining a Search and Destroy match under way: the
    bots (renamed by their respawns) and the rounds stay as they are."""

    def setUp(self):
        login_flow.REPLAY_PATH = str(REPLAY)
        login_flow.bots.BOTS_ENABLED = True
        matchstate.MATCH.players.clear()
        login_flow.bots._PLAYERS.clear()
        login_flow.bots._STATE["finished"] = False
        for t in (login_flow._round_clock, login_flow._round_started):
            t.clear()
        login_flow._finished.clear()
        login_flow.snd.reset()
        self.addCleanup(login_flow.snd.reset)
        self.handler = login_flow.make_login_handler(None)
        self.a = FakeSession(b"A" * 16, 1)
        self.b = FakeSession(b"B" * 16, 2)
        for s in (self.a, self.b):
            login_flow._match_mode[s.launch_id] = 5
        list(self.handler(self.a, Frame(0, bytes.fromhex("770000000000000000010000000000"))))
        list(self.handler(self.a, Frame(0, bytes.fromhex("85071404000000"))))   # A's round is live

    def tearDown(self):
        matchstate.MATCH.players.clear()
        login_flow.bots._PLAYERS.clear()
        login_flow.bots._STATE["bots"].clear()
        for s in (self.a, self.b):
            login_flow._match_mode.pop(s.launch_id, None)
            login_flow._round_clock.pop(s.launch_id, None)

    def test_bots_and_rounds_stay(self):
        bots = login_flow.bots
        snd = login_flow.snd
        self.assertTrue(snd.active())
        victim = sorted(bots._STATE["bots"])[0]
        bots._STATE["bots"][victim]["hp"] = 0
        new_ent = struct.unpack_from("<I", bots.resurrect(victim)[0], 6)[0]
        snd.S["round"], snd.S["score"] = 3, {0: 1, 1: 1}
        list(self.handler(self.b, Frame(0, bytes.fromhex("770000000000000000010000000000"))))
        self.assertIn(new_ent, bots._STATE["bots"])
        self.assertNotIn(victim, bots._STATE["bots"])
        start_b = list(self.handler(self.b, Frame(0, bytes.fromhex("85071404000000"))))
        self.assertIn(b"\x3b\x0a", start_b)
        self.assertEqual(snd.S["round"], 3)
        self.assertEqual(snd.S["score"], {0: 1, 1: 1})
