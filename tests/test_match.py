# SPDX-License-Identifier: AGPL-3.0-only
"""Two simulated players in one match: announcements, relays and leaving."""

from pathlib import Path
import struct
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sightline_dev.testpaths import REPLAY_17 as _REPLAY_17  # noqa: E402

from ironsight_retail.protocol import Frame  # noqa: E402
from sightline_dev import login_flow, matchstate  # noqa: E402

REPLAY = Path(_REPLAY_17)


def _all_extras(case):
    """Turn on every official extra (bots.EXTRAS) for one test."""
    from sightline_dev import bots
    saved = dict(bots.EXTRAS)
    bots.set_extras({"official_extras": True})
    case.addCleanup(bots.EXTRAS.update, saved)


_WAS: dict = {}


def setUpModule():
    _WAS.update(bots=login_flow.bots.BOTS_ENABLED, replay=login_flow.REPLAY_PATH, store=login_flow._KEEP.get("store"),
                players=dict(login_flow.bots._PLAYERS))


def tearDownModule():
    """These matches are played without bots; the files after this one want theirs."""
    login_flow.bots.BOTS_ENABLED, login_flow.REPLAY_PATH = _WAS["bots"], _WAS["replay"]
    login_flow._KEEP["store"] = _WAS["store"]
    # the players of the last match too: their ids (8193 ...) are a bot's or an NPC's in another file's
    login_flow.bots._PLAYERS.clear()
    login_flow.bots._PLAYERS.update(_WAS["players"])


class FakeSession:
    def __init__(self, launch_id, account_id):
        self.launch_id = launch_id
        self.account_id = account_id
        self.pushed = []
        self.push = self.pushed.append


class FakeUDP:
    def __init__(self):
        self.sent = []

    def push(self, launch_id, payload):
        self.sent.append((launch_id, payload))
        return True


@unittest.skipUnless(REPLAY.exists(), "needs the recorded replay")
class MatchTests(unittest.TestCase):
    def setUp(self):
        login_flow.REPLAY_PATH = str(REPLAY)
        matchstate.MATCH.players.clear()
        login_flow.bots.BOTS_ENABLED = False
        self.handler = login_flow.make_login_handler(None)

    def call(self, session, payload):
        return list(self.handler(session, Frame(0, payload)))

    def test_queued_in_just_after_the_end_is_told(self):
        """Oct 29, a player: in 1 s after a Free For All ended, a new match of
        their own, and the others' gg in chat; now a line explains it."""
        a = FakeSession(b"A" * 16, 1)
        self.call(a, bytes.fromhex("770000000000000000010000000000"))
        login_flow._finished.add(a.launch_id)
        login_flow.bots._STATE["finished"] = True
        self.addCleanup(login_flow._finished.discard, a.launch_id)
        lines, timers = [], []
        saved_push, saved_timer = login_flow._push_aid, login_flow.threading.Timer
        login_flow._push_aid = lambda aid, msgs: lines.append((aid, msgs))

        class T:
            def __init__(self, delay, fn):
                timers.append(fn)
                self.daemon = True

            def start(self):
                pass
        login_flow.threading.Timer = T
        try:
            b = FakeSession(b"B" * 16, 2)
            self.call(b, bytes.fromhex("770000000000000000020000000000"))
            for fn in timers:
                fn()
        finally:
            login_flow._push_aid, login_flow.threading.Timer = saved_push, saved_timer
        told = [m for aid, msgs in lines if aid == 2 for m in msgs]
        self.assertTrue(any("j\x00u\x00s\x00t\x00 \x00e\x00n\x00d\x00e\x00d".encode("latin1") in m for m in told))
        self.assertFalse(login_flow.bots._STATE.get("finished"))      # a new match

    def test_the_last_match_s_entry_sends_nobody_out_of_the_next(self):
        """The background check runs while the new match is still being set up: the player joining has sent nothing yet, and
        their last entry was minutes ago."""
        a = FakeSession(b"A" * 16, 1)
        self.call(a, bytes.fromhex("770000000000000000010000000000"))
        matchstate.MATCH.players.clear()
        login_flow._entered_at[a.launch_id] = login_flow.time.monotonic() - 505.0
        login_flow._udp_seen[a.launch_id] = login_flow.time.monotonic() - 40.0
        out, real = [], login_flow.new_match

        def slow():
            login_flow._reap_silent()
            return real()
        with mock.patch.object(login_flow, "udp_never_out", lambda p, s: out.append(s)), \
                mock.patch.object(login_flow, "new_match", slow):
            self.call(a, bytes.fromhex("770000000000000000010000000000"))
        self.assertEqual(out, [])
        self.addCleanup(login_flow._udp_never_out.discard, a.launch_id)

    def test_lobby_reply_builds(self):
        a = FakeSession(b"L" * 16, 1)
        out = login_flow.enter_lobby_reply(a)
        self.assertEqual(out[0], b"\x2e")
        self.assertTrue(any(p[0] == 0x27 for p in out))

    def test_solo_opening_has_no_recorded_players(self):
        a = FakeSession(b"A" * 16, 1)
        out = self.call(a, bytes.fromhex("770000000000000000010000000000"))
        self.assertEqual(out[0][0], 0x77)
        self.assertFalse([p for p in out if p[0] == 0xAF])
        # the player's own 93 comes in answer to the client's 93, not here
        # (test_own_93: the game set the weapons up twice on the first life)
        self.assertNotIn(b"\x93" + struct.pack("<I", 1), out)
        self.assertEqual(out[-1], b"\x78")

    def test_late_joiner_gets_the_running_score(self):
        """UpdateTeamScore 3e in the opening carries the score so far
        (Oct 24: joined a running match, scoreboard at 0:0)."""
        import time as _time
        saved = dict(login_flow.bots._STATE.get("score", {}))
        first = FakeSession(b"P" * 16, 4)
        # (Dec 17) another test's last UDP time for this launch id let the background thread's _reap_silent drop
        # "p" as gone silent mid-test (score 0:0, flaky in the full run)
        for d in (login_flow._udp_seen, login_flow._entered_at):
            d.pop(first.launch_id, None)
        login_flow._udp_never_out.discard(first.launch_id)
        other = matchstate.Player(first.launch_id, 4, "p", matchstate.FIRST_ENTITY + 0x10, 0, first)
        matchstate.MATCH.players[first.launch_id] = other
        login_flow._round_clock[first.launch_id] = _time.monotonic() - 60
        login_flow._match_mode[first.launch_id] = 1
        login_flow.bots._STATE["score"] = {0: 7, 1: 12}
        try:
            out = login_flow.match_opening(5, matchstate.FIRST_ENTITY, (other,), 1)
            score = [p for p in out if p[0] == 0x3E]
            self.assertEqual(len(score), 1)
            self.assertEqual(struct.unpack_from("<II", score[0], 5), (7, 12))
            self.assertEqual(len(score[0]), 25)
        finally:
            login_flow.bots._STATE["score"] = saved
            login_flow._round_clock.pop(first.launch_id, None)
            login_flow._match_mode.pop(first.launch_id, None)
            matchstate.MATCH.players.pop(first.launch_id, None)

    def test_two_players_see_each_other_and_relay(self):
        _all_extras(self)
        a = FakeSession(b"A" * 16, 1)
        b = FakeSession(b"B" * 16, 2)
        self.call(a, bytes.fromhex("770000000000000000010000000000"))
        out_b = self.call(b, bytes.fromhex("770000000000000000010000000000"))
        pa, pb = matchstate.MATCH.by_launch(a.launch_id), matchstate.MATCH.by_launch(b.launch_id)
        self.assertNotEqual(pa.entity, pb.entity)
        # B's opening announces A; B's own entity is used in its EnterGame.
        adds = [p for p in out_b if p[0] == 0xAF]
        self.assertEqual(len(adds), 1)
        self.assertEqual(adds[0][1:5], struct.pack("<I", 1))
        self.assertIn(struct.pack("<I", pb.entity), out_b[0])
        # A was told about B.
        self.assertEqual(a.pushed[0][0], 0xAF)
        self.assertEqual(a.pushed[0][1:5], struct.pack("<I", 2))
        # A weapon switch from A reaches B with A's entity added.
        a.pushed.clear(); b.pushed.clear()
        self.call(a, bytes.fromhex("85001404000000"))
        self.assertEqual(b.pushed[0], b"\x85" + struct.pack("<I", pa.entity) + bytes.fromhex("001404000000"))
        # then SyncBulletCount for that weapon (official, after every 85)
        self.assertEqual([p[0] for p in b.pushed], [0x85, 0x9C])
        self.assertEqual(b.pushed[1][1:5], struct.pack("<I", pa.entity))
        # A sub-action that carries A's entity is relayed as is.
        f3 = b"\xf3" + struct.pack("<I", pa.entity) + b"\x14\x00"
        self.call(a, f3)
        self.assertIn(f3, b.pushed)
        # Movement over UDP fans out to B.
        udp = FakeUDP()
        login_flow.lanes.ACTIVE_UDP_LANE = udp
        try:
            inner = b"\x84\x01\x22" + struct.pack("<I", pa.entity) + bytes(37)
            dgram = (b"\x01" + struct.pack("<H", 8 + 3 + len(inner) + 4) + b"K" * 8
                     + b"\x00" + struct.pack("<H", len(inner)) + inner + bytes(4))
            echo = login_flow.udp_handler(a, dgram)
        finally:
            login_flow.lanes.ACTIVE_UDP_LANE = None
        self.assertEqual(len(echo), 1)          # first packet: the keep-alive (the echo itself runs one packet late)
        self.assertEqual(udp.sent[0][0], b.launch_id)
        self.assertEqual(udp.sent[0][1][14], 0xC7)
        # A leaves: B gets RemovePlayer, A gets the 83 echo.
        b.pushed.clear()
        out = self.call(a, b"\x83")
        self.assertEqual(out, [b"\x83"])
        self.assertEqual(b.pushed, [b"\xb0" + struct.pack("<I", 1)])
        self.assertIsNone(matchstate.MATCH.by_launch(a.launch_id))


    def test_no_bot_states_on_the_podium(self):
        """Nov 5, a player (Front Line, Downtown): once FinishGame is out the
        bots' states stop, so the game can put the winners on the podium
        spots (they kept the bots where they stood, crouched and aiming)."""
        from unittest import mock
        a = FakeSession(b"Q" * 16, 7)
        self.call(a, bytes.fromhex("770000000000000000010000000000"))
        pa = matchstate.MATCH.by_launch(a.launch_id)
        marker = b"\xc7" + struct.pack("<I", 0x7f0001) + b"BOTSTATE"
        udp = FakeUDP()
        login_flow.lanes.ACTIVE_UDP_LANE = udp
        self.addCleanup(setattr, login_flow.lanes, "ACTIVE_UDP_LANE", None)
        self.addCleanup(login_flow._finished.discard, a.launch_id)
        inner = b"\x84\x01\x22" + struct.pack("<I", pa.entity) + bytes(37)
        dgram = (b"\x01" + struct.pack("<H", 8 + 3 + len(inner) + 4) + b"K" * 8
                 + b"\x00" + struct.pack("<H", len(inner)) + inner + bytes(4))

        def states(finished):
            (login_flow._finished.add if finished else login_flow._finished.discard)(a.launch_id)
            with mock.patch.object(login_flow.bots, "state_inner", return_value=[marker]), \
                 mock.patch.object(login_flow, "match_settings", return_value={"bot_state_every": 1}):
                out = b"".join(d for _ in range(3) for d in login_flow.udp_handler(a, dgram))
            return b"BOTSTATE" in out
        self.assertTrue(states(False))
        self.assertFalse(states(True))


@unittest.skipUnless(REPLAY.exists(), "needs the recorded replay")
class BotTests(unittest.TestCase):
    def setUp(self):
        login_flow.REPLAY_PATH = str(REPLAY)
        matchstate.MATCH.players.clear()
        self.bots = login_flow.bots
        self.bots.BOTS_ENABLED = True
        self.bots.RESPAWN = True          # an earlier test's Search and Destroy match leaves it off (snd.start)
        self.handler = login_flow.make_login_handler(None)

    def tearDown(self):
        self.bots.BOTS_ENABLED = False

    def test_official_damage(self):
        b = self.bots
        self.assertEqual(b.gun_damage(1, 2, 500.0), 33.0)                 # AK12 chest, close
        self.assertAlmostEqual(b.gun_damage(1, 0, 500.0), 52.8)           # head x1.6
        self.assertAlmostEqual(b.gun_damage(1, 2, 2500.0), 27.0)          # halfway through falloff
        self.assertEqual(b.gun_damage(1, 2, 9000.0), 21.0)                # past max range
        self.assertGreaterEqual(b.gun_damage(0x70, 2, 1000.0), 100.0)     # DSR1 body shot kills
        self.assertIsNone(b.gun_damage(220, 2, 100.0))                    # frag grenade: not a bullet
        head = bytes(54) + bytes.fromhex("0000003000c441")
        self.assertEqual(b.hit_part(head), 0)
        self.assertEqual(b.hit_part(bytes(61)), 2)                        # unknown -> chest

    def test_bots_join_take_hits_die_and_respawn(self):
        _all_extras(self)
        a = FakeSession(b"A" * 16, 1)
        out = list(self.handler(a, Frame(0, bytes.fromhex("770000000000000000010000000000"))))
        adds = [p for p in out if p[0] == 0xAF]
        self.assertEqual(len(adds), self.bots.BOT_COUNT)
        bot = next(iter(self.bots._STATE["bots"]))
        self.assertTrue(any(p[0] == 0x93 and struct.pack("<I", bot) not in p and len(p) > 5 for p in out))
        me = matchstate.MATCH.by_launch(a.launch_id)
        hit = (b"\x90" + struct.pack("<II", bot, me.entity) + b"\x70\x00" + bytes(40) + b"\x03\x02" + bytes(13))
        self.bots.REAL_DAMAGE = False    # flat 34 per hit: three hits to kill
        self.addCleanup(setattr, self.bots, "REAL_DAMAGE", True)
        for _ in range(3):
            self.bots.on_hit(hit, login_flow._broadcast)
        ops = [p[0] for p in a.pushed]
        self.assertEqual(ops.count(0xBF), 3 if self.bots.SEND_ATTACK else 0)
        self.assertEqual(ops.count(0xB9), 3)
        self.assertEqual(ops.count(0xAE), 1)
        # respawn after the timer
        self.bots._STATE["timers"][:] = [(0.0, fn) for _t, fn in self.bots._STATE["timers"]]
        self.bots.run_timers()
        bd = next(p for p in reversed(a.pushed) if p[0] == 0xBD)
        tail = a.pushed[a.pushed.index(bd):]
        # the official order (bots.resurrect): bd, ExecuteSkill, NoDamageMode,
        # DronePacket, ChangeHP, ChangeWeapon, SyncBulletCount,
        # FinishSetCharacter, ChangeSubAction
        self.assertEqual([p[0] for p in tail[:9]],
                         [0xBD, 0xC3, 0xBA, 0xD2, 0xB9, 0x85, 0x9C, 0x93, 0xF3])
        ammo = tail[6]
        self.assertEqual(len(ammo), 19)
        self.assertEqual(struct.unpack_from("<I", ammo, 1)[0], struct.unpack_from("<I", bd, 6)[0])
        # the kill before it: d2 + ad for killer and victim, c3 with no skills
        kill_at = next(i for i, p in enumerate(a.pushed) if p[0] == 0xAE)
        self.assertEqual([p[0] for p in a.pushed[kill_at - 5:kill_at]], [0xD2, 0xAD, 0xD2, 0xAD, 0xC3])
        self.assertEqual(len(a.pushed[kill_at - 1]), 5)
        # the bot comes back under the new entity id named in bd
        old, flag, new = struct.unpack_from("<IBI", bd, 1)
        self.assertEqual((old, flag), (bot, 0))          # Team Deathmatch's flag (login_flow.bd_flag)
        self.assertNotIn(bot, self.bots._STATE["bots"])
        self.assertGreater(self.bots._STATE["bots"][new]["hp"], 0)
        states = self.bots.state_inner(0, b"\0\0\0\0") if hasattr(self.bots, "state_inner") else []

    def test_headshot_kill_reward(self):
        _all_extras(self)
        a = FakeSession(b"A" * 16, 1)
        list(self.handler(a, Frame(0, bytes.fromhex("770000000000000000010000000000"))))
        bot = next(iter(self.bots._STATE["bots"]))
        me = matchstate.MATCH.by_launch(a.launch_id)
        head = bytes.fromhex("0000003000c441")
        hit = (b"\x90" + struct.pack("<II", bot, me.entity) + b"\x70\x00" + bytes(36) + b"\x03\x02"
               + struct.pack("<f", 500.0) + b"\x00" + head)
        self.assertEqual(self.bots.hit_part(hit), 0)
        login_flow.drones.points(me.entity, login_flow._player_score(me.entity))   # the match's first c9
        a.pushed.clear()
        for _ in range(5):
            self.bots.on_hit(hit, login_flow._broadcast)
            if any(p[0] == 0xAE for p in a.pushed):
                break
        ae = next(p for p in a.pushed if p[0] == 0xAE)
        self.assertEqual(struct.unpack_from("<H", ae, 18)[0], 0x8001)      # headshot kill
        lethal = [p for p in a.pushed[:a.pushed.index(ae)] if p[0] == 0xBF][-1]
        self.assertEqual(struct.unpack_from("<f", lethal, 6)[0], 0.0)      # official: HP 0 on the kill
        cd = [p for p in a.pushed if p[0] == 0xCD]
        self.assertEqual(len(cd), 1)
        self.assertEqual(len(cd[0]), 37)
        self.assertEqual(struct.unpack_from("<IHHI", cd[0], 1), (9, 0x8001, 0, 100))
        self.assertLess(a.pushed.index(cd[0]), a.pushed.index(ae))
        # then the drone points with the kill's in them (official: c9 within
        # 50 ms of every cd; Oct 29, a player)
        self.assertIn(me.entity, login_flow.drones._P)
        c9 = a.pushed[a.pushed.index(cd[0]) + 1]
        self.assertEqual(c9[:1], b"\xc9")
        self.assertGreaterEqual(struct.unpack_from("<H", c9, 1)[0], 100)       # the kill's 100

    def test_grenade_is_announced_and_explodes(self):
        a = FakeSession(b"A" * 16, 1)
        list(self.handler(a, Frame(0, bytes.fromhex("770000000000000000010000000000"))))
        throw = bytes.fromhex("9b00b1040000dc0063f380440aaa964384988ac41f65d7417fd824c2000000807461163f3fd7e73e99b52b3f000000000000000000000000000000008c0a000000")
        self.bots.on_throw(throw, login_flow._broadcast)
        self.assertEqual(a.pushed[-1][0], 0x9B)
        self.assertEqual(len(a.pushed[-1]), 70)
        self.bots._STATE["timers"][:] = [(0.0, fn) for _t, fn in self.bots._STATE["timers"]]
        self.bots.run_timers()
        self.assertEqual([p[0] for p in a.pushed[-2:]], [0x99, 0x8F])
        self.assertEqual(len(a.pushed[-1]), 34)
        self.assertEqual(len(a.pushed[-2]), 18)


if __name__ == "__main__":
    unittest.main()


class BotModeTimerTest(unittest.TestCase):
    def test_bot_mode_info_layout(self):
        from sightline_dev import login_flow
        d = login_flow.bot_mode_info(17, 1234)
        self.assertEqual(d[:2], b"\xd0\x11")
        self.assertEqual(len(d), 2 + 8 + 28)
        self.assertEqual(struct.unpack_from("<i", d, 6)[0], 1234)
        # the respawn wait the game counts down: the mode's own (Team
        # Deathmatch 1 s, as officially: ours said 3)
        self.assertEqual(struct.unpack_from("<7I", login_flow.bot_mode_info(1, 0), 10), (1000,) * 6 + (0,))

    def test_finish_game(self):
        from sightline_dev import login_flow
        self.assertEqual(len(login_flow.finish_game(1)), 1 + 14)

    def test_line_of_sight(self):
        import base64
        from sightline_dev import bots
        # 10x1 grid, cell 50: walkable except cells 3..6
        bits = bytearray(2)
        for i in (0, 1, 2, 7, 8, 9):
            bits[i >> 3] |= 1 << (i & 7)
        bots.set_walkgrid({"x0": 0, "z0": 0, "cell": 50, "nx": 10, "nz": 1,
                           "bits": base64.b64encode(bytes(bits)).decode()})
        try:
            self.assertFalse(bots.line_of_sight([25, 0, 25], [475, 0, 25]))
            self.assertTrue(bots.line_of_sight([25, 0, 25], [125, 0, 25]))
            self.assertFalse(bots.line_of_sight([25, 0, 25], [125, 400, 25]))
        finally:
            bots.set_walkgrid(None)


class LobbyAfterResult(unittest.TestCase):
    @unittest.skipUnless(Path(REPLAY).is_file(), "needs the lobby recording")
    def test_full_lobby_once_after_a_finished_match(self):
        from sightline_dev import login_flow
        login_flow.REPLAY_PATH = str(REPLAY)
        s = FakeSession(b"R" * 16, 1)
        login_flow._lobby_sent.discard(s.launch_id)
        first = login_flow.enter_lobby_reply(s)
        self.assertGreater(len(first), 1)
        self.assertEqual(login_flow.enter_lobby_reply(s), [b"\x2e"])        # early leave: EnterLobby only
        login_flow._finished.add(s.launch_id)
        try:
            again = login_flow.enter_lobby_reply(s)
            self.assertGreater(len(again), 1)                                 # rewards screen needs the data
            self.assertEqual(login_flow.enter_lobby_reply(s), [b"\x2e"])    # once per finished match
        finally:
            login_flow._finished.discard(s.launch_id)
            login_flow._results_lobby.discard(s.launch_id)
            login_flow._lobby_sent.discard(s.launch_id)


@unittest.skipUnless(REPLAY.exists(), "needs the recorded replay")
class PlayerRespawnNewEntity(unittest.TestCase):
    def setUp(self):
        from sightline_dev import login_flow
        login_flow.REPLAY_PATH = str(REPLAY)
        matchstate.MATCH.players.clear()
        login_flow.bots.BOTS_ENABLED = False
        self.lf = login_flow
        self.handler = login_flow.make_login_handler(None)

    def test_respawn_gives_a_new_entity(self):
        lf, b = self.lf, self.lf.bots
        a, c = FakeSession(b"A" * 16, 1), FakeSession(b"C" * 16, 2)
        list(self.handler(a, Frame(0, bytes.fromhex("770000000000000000010000000000"))))
        list(self.handler(c, Frame(0, bytes.fromhex("770000000000000000010000000000"))))
        pa = matchstate.MATCH.by_launch(a.launch_id)
        old = pa.entity
        b.note_player(old, (0, 0, 0))
        b._PLAYERS[old]["dead"] = True
        a.pushed.clear(); c.pushed.clear()
        lf._respawn_everywhere(old)
        new = pa.entity
        self.assertNotEqual(new, old)
        self.assertEqual(b.current_entity(old), new)
        self.assertIn(new, b._PLAYERS)
        self.assertNotIn(old, b._PLAYERS)
        own = [m for m in a.pushed if m[0] == 0x8D]
        self.assertEqual(struct.unpack_from("<I", own[0], 2)[0], new)
        bd = [m for m in c.pushed if m[0] == 0xBD]
        # official Team Deathmatch: flag 0, for everyone and the player alike
        self.assertEqual(struct.unpack_from("<IBI", bd[0], 1), (old, 0, new))
        mine = [m for m in a.pushed if m[0] == 0xBD]
        self.assertEqual([struct.unpack_from("<IBI", m, 1) for m in mine], [(old, 0, new)])

    def test_round_modes_respawn_with_flag_one(self):
        # official, 70,961 of 70,963 bd in Search and Destroy, Secure Point
        # and Pistol Match: flag 1, the player's own too (Oct 31)
        lf, b = self.lf, self.lf.bots
        self.assertEqual([lf.bd_flag(m) for m in (1, 2, 5, 14, 53, 55, 59, 61, 64, 71)],
                         [0, 0, 1, 1, 0, 0, 1, 0, 1, 0])
        a, c = FakeSession(b"A" * 16, 1), FakeSession(b"C" * 16, 2)
        list(self.handler(a, Frame(0, bytes.fromhex("770000000000000000010000000000"))))
        list(self.handler(c, Frame(0, bytes.fromhex("770000000000000000010000000000"))))
        pa = matchstate.MATCH.by_launch(a.launch_id)
        saved = dict(lf._match_mode)
        self.addCleanup(lambda: (lf._match_mode.clear(), lf._match_mode.update(saved)))
        lf._match_mode[a.launch_id] = lf._match_mode[c.launch_id] = 5
        old = pa.entity
        b.note_player(old, (0, 0, 0))
        b._PLAYERS[old]["dead"] = True
        a.pushed.clear(); c.pushed.clear()
        lf._respawn_everywhere(old)
        for s in (a, c):
            bd = [struct.unpack_from("<IBI", m, 1) for m in s.pushed if m[0] == 0xBD]
            self.assertEqual(bd, [(old, 1, pa.entity)])

    def test_round_start_revives_each_player_alone(self):
        # Oct 24, Cruise Search and Destroy: every player's 8D went to
        # everyone at the round start, and one player took over another
        lf, b = self.lf, self.lf.bots
        a, c = FakeSession(b"A" * 16, 1), FakeSession(b"C" * 16, 2)
        list(self.handler(a, Frame(0, bytes.fromhex("770000000000000000010000000000"))))
        list(self.handler(c, Frame(0, bytes.fromhex("770000000000000000010000000000"))))
        pa, pc = matchstate.MATCH.by_launch(a.launch_id), matchstate.MATCH.by_launch(c.launch_id)
        olds = (pa.entity, pc.entity)
        a.pushed.clear(); c.pushed.clear()
        pushes = []
        revive = lf._round_reviver(pushes)
        for e, pos in zip(olds, ([100.0, 5.0, 200.0], [-300.0, 5.0, 40.0])):
            b.reset_player(e)
            self.assertEqual(revive(e, pos), [])       # nothing for everyone
        self.assertEqual((a.pushed, c.pushed), ([], []))   # after the round's broadcast
        lf._send_round_pushes(pushes)
        self.assertNotIn(pa.entity, olds)
        self.assertNotIn(pc.entity, olds)

        def own(s):
            return [struct.unpack_from("<I", m, 2)[0] for m in s.pushed if m[0] == 0x8D]

        def others(s):
            return [struct.unpack_from("<IBI", m, 1) for m in s.pushed if m[0] == 0xBD]
        self.assertEqual(own(a), [pa.entity])
        self.assertEqual(own(c), [pc.entity])
        self.assertIn((olds[1], 0, pc.entity), others(a))
        self.assertIn((olds[0], 0, pa.entity), others(c))
        self.assertEqual(others(a).count((olds[0], 0, pa.entity)), 1)     # its own, once
        # the spot the round picked, and spawn protection for the new entity
        block = next(m for m in a.pushed if m[0] == 0x8D)[6:]
        self.assertEqual(struct.unpack_from("<3f", block, len(block) - 35 + 8), (100.0, 5.0, 200.0))
        self.assertIn(b.no_damage(pa.entity)[:5], [m[:5] for m in a.pushed if m[0] == 0xBA])
        self.assertIn(b.no_damage(pa.entity)[:5], [m[:5] for m in c.pushed if m[0] == 0xBA])

    def test_setting_keeps_the_old_entity(self):
        lf = self.lf
        a = FakeSession(b"A" * 16, 1)
        list(self.handler(a, Frame(0, bytes.fromhex("770000000000000000010000000000"))))
        pa = matchstate.MATCH.by_launch(a.launch_id)
        old = pa.entity
        ms = lf.match_settings
        lf.match_settings = lambda: {"respawn_new_entity": False}
        try:
            lf._respawn_everywhere(old)
        finally:
            lf.match_settings = ms
        self.assertEqual(pa.entity, old)


@unittest.skipUnless(REPLAY.exists(), "needs the recorded replay")
class DieCommand(unittest.TestCase):
    def test_die_then_respawn_under_a_new_entity(self):
        from sightline_dev import login_flow as lf
        lf.REPLAY_PATH = str(REPLAY)
        matchstate.MATCH.players.clear()
        lf.bots.BOTS_ENABLED = True
        self.addCleanup(setattr, lf.bots, "BOTS_ENABLED", False)
        lf.bots.RESPAWN = True            # (as BotTests.setUp)
        h = lf.make_login_handler(None)
        a = FakeSession(b"A" * 16, 1)
        list(h(a, Frame(0, bytes.fromhex("770000000000000000010000000000"))))
        me = matchstate.MATCH.by_launch(a.launch_id)
        old = me.entity
        lf.bots.note_player(old, (0, 0, 0))
        a.pushed.clear()
        self.assertTrue(lf.bots.debug_kill_player(old, lf._broadcast, lf._respawn_everywhere))
        self.assertTrue(any(m[0] == 0xAE for m in a.pushed))
        # the death screen names the bot: an Attack bf from it comes first
        bf = [m for m in a.pushed if m[0] == 0xBF]
        self.assertTrue(bf and struct.unpack_from("<I", bf[0], 1)[0] == old)
        self.assertTrue(lf.bots.is_bot(struct.unpack_from("<I", bf[0], 14)[0]))
        lf.bots._STATE["timers"][:] = [(0.0, fn) for _t, fn in lf.bots._STATE["timers"]]
        lf.bots.run_timers()
        self.assertNotEqual(me.entity, old)
        rs = [m for m in a.pushed if m[0] == 0x8D]
        self.assertEqual(struct.unpack_from("<I", rs[-1], 2)[0], me.entity)
        self.assertTrue(any(m[0] == 0xBA and struct.unpack_from("<I", m, 1)[0] == me.entity for m in a.pushed))


@unittest.skipUnless(REPLAY.exists(), "needs the recorded replay")
class OfficialReplies(unittest.TestCase):
    def setUp(self):
        from sightline_dev import login_flow
        login_flow.REPLAY_PATH = str(REPLAY)
        matchstate.MATCH.players.clear()
        login_flow.bots.BOTS_ENABLED = False
        self.h = login_flow.make_login_handler(None)

    def test_93_answered_to_everyone(self):
        a, b = FakeSession(b"A" * 16, 7), FakeSession(b"B" * 16, 8)
        list(self.h(a, Frame(0, bytes.fromhex("770000000000000000010000000000"))))
        list(self.h(b, Frame(0, bytes.fromhex("770000000000000000010000000000"))))
        b.pushed.clear()
        out = list(self.h(a, Frame(0, b"\x93")))
        self.assertEqual(out, [b"\x93" + struct.pack("<I", 7)])
        self.assertIn(b"\x93" + struct.pack("<I", 7), b.pushed)

    def test_85_echoed_to_sender(self):
        a = FakeSession(b"A" * 16, 7)
        list(self.h(a, Frame(0, bytes.fromhex("770000000000000000010000000000"))))
        me = matchstate.MATCH.by_launch(a.launch_id)
        out = list(self.h(a, Frame(0, bytes.fromhex("85001404000000"))))
        self.assertIn(b"\x85" + struct.pack("<I", me.entity) + bytes.fromhex("001404000000"), out)


@unittest.skipUnless(REPLAY.exists(), "needs the recorded replay")
class SelfEchoes(unittest.TestCase):
    def setUp(self):
        from sightline_dev import login_flow
        self.lf = login_flow
        login_flow.REPLAY_PATH = str(REPLAY)
        matchstate.MATCH.players.clear()
        login_flow.bots.BOTS_ENABLED = False
        self.h = login_flow.make_login_handler(None)

    def test_f3_comes_back_to_the_sender(self):
        a = FakeSession(b"A" * 16, 7)
        list(self.h(a, Frame(0, bytes.fromhex("770000000000000000010000000000"))))
        me = matchstate.MATCH.by_launch(a.launch_id)
        f3 = b"\xf3" + struct.pack("<I", me.entity) + b"\x14\x02"
        f0 = b"\xf0" + struct.pack("<I", me.entity) + bytes.fromhex("010000000000000000")
        # ChangeSubAction f3 comes back, as official (the drone tablet's deploy
        # ends on it: Oct 25, the owner's ghost LAWS); WeaponTrigger f0 doesn't
        # (own echoes off since Oct 22: kills felt faster without them)
        self.assertIn(f3, list(self.h(a, Frame(0, f3))))
        self.assertFalse([m for m in self.h(a, Frame(0, f0)) if m[:1] == b"\xf0"])
        real = self.lf.match_settings
        self.lf.match_settings = lambda: dict(real(), echo_own_subactions=False)
        self.addCleanup(setattr, self.lf, "match_settings", real)
        self.assertNotIn(f3, list(self.h(a, Frame(0, f3))))
        self.lf.match_settings = lambda: dict(real(), echo_own_actions=True)
        self.assertIn(f3, list(self.h(a, Frame(0, f3))))

    def test_respawned_player_gets_bd_too(self):
        _all_extras(self)
        a = FakeSession(b"A" * 16, 7)
        list(self.h(a, Frame(0, bytes.fromhex("770000000000000000010000000000"))))
        me = matchstate.MATCH.by_launch(a.launch_id)
        old = me.entity
        a.pushed.clear()
        self.lf._respawn_everywhere(old)
        ops = [m[0] for m in a.pushed]
        self.assertEqual(ops[:2], [0x8D, 0xBD])
        self.assertEqual(struct.unpack_from("<IBI", a.pushed[1], 1), (old, 0, me.entity))
        # official: the skills and the DronePacket come with every respawn
        self.assertEqual(ops[2:4], [0xC3, 0xD2])
        self.assertEqual(a.pushed[2][1:5], struct.pack("<I", me.account_id))
        self.assertEqual(len(a.pushed[2]), 17)
        self.assertEqual(a.pushed[3], b"\xd2\x00" + struct.pack("<I", me.account_id) + bytes(3))
        # every ChangeWeapon brings the gun's tracked magazine, as on the
        # official server (the first one after a respawn: full)
        out = list(self.h(a, Frame(0, bytes.fromhex("85001404000000"))))
        ammo = [m for m in out if m[0] == 0x9C]
        self.assertEqual(len(ammo), 1)
        self.assertEqual(ammo[0][1:5], struct.pack("<I", me.entity))
        out = list(self.h(a, Frame(0, bytes.fromhex("85001404000000"))))
        self.assertEqual([m for m in out if m[0] == 0x9C], ammo)
        # "own_ammo_sync": false: only the first one after a respawn
        orig = self.lf.match_settings
        self.lf.match_settings = lambda: dict(orig(), own_ammo_sync=False)
        try:
            out = list(self.h(a, Frame(0, bytes.fromhex("85001404000000"))))
            self.assertFalse([m for m in out if m[0] == 0x9C])
        finally:
            self.lf.match_settings = orig


@unittest.skipUnless(REPLAY.exists(), "needs the recorded replay")
class RejoinAfterRespawn(unittest.TestCase):
    def test_no_ghost_of_the_respawned_entity(self):
        from sightline_dev import login_flow as lf
        lf.REPLAY_PATH = str(REPLAY)
        matchstate.MATCH.players.clear()
        lf.bots.BOTS_ENABLED = False
        h = lf.make_login_handler(None)
        a = FakeSession(b"G" * 16, 1)
        list(h(a, Frame(0, bytes.fromhex("770000000000000000010000000000"))))
        old = matchstate.MATCH.by_launch(a.launch_id).entity
        lf._respawn_everywhere(old)
        ghost = matchstate.MATCH.by_launch(a.launch_id).entity
        self.assertIn(ghost, lf.bots._PLAYERS)
        list(h(a, Frame(0, bytes.fromhex("770000000000000000010000000000"))))
        self.assertNotIn(ghost, lf.bots._PLAYERS)
        self.assertNotIn(ghost, lf.bots._PIDS)


class OneMapPerMatch(unittest.TestCase):
    """Oct 22: a second Quick Play room voted Rust while a Cloud9 match was
    on; both players ended up in one match on two maps."""

    def test_a_room_counting_down_joins_the_running_match(self):
        import time as _time
        saved = dict(login_flow._MATCH_INFO)
        self.addCleanup(lambda: (login_flow._MATCH_INFO.clear(), login_flow._MATCH_INFO.update(saved)))
        matchstate.MATCH.players.clear()
        login_flow._MATCH_INFO.clear()
        self.assertIsNone(login_flow._live_match("B"))
        login_flow._MATCH_INFO.update(map=1005, mode=1, started_at=_time.monotonic(), starter="A")
        self.assertEqual(login_flow._live_match("B")["map"], 1005)
        self.assertIsNone(login_flow._live_match("A"))     # the starter's own match
        login_flow._MATCH_INFO["started_at"] = _time.monotonic() - 1000   # long over, nobody in it
        self.assertIsNone(login_flow._live_match("B"))


class BreakableObjects(unittest.TestCase):
    """Official: windows (kinds 0x50/0x60/0x70) start at 71 HP, the rest at 100,
    and each hit takes the gun's damage (a player, Oct 22: windows needed 10
    shots; Dec 6, a player: glass took too much, a DSR shot should crack it)."""

    def shoot(self, key, weapon, n=6):
        login_flow._STATIC.clear()
        hit = b"\x9d" + struct.pack("<I", 1) + key + struct.pack("<H", weapon) + bytes(24)
        hps = []
        for _ in range(n):
            out = login_flow.static_hit(hit)
            if not out:
                break
            hps.append(round(struct.unpack_from("<f", out[0], 9)[0]))
        return hps

    def test_a_sniper_shot_breaks_a_window(self):
        self.assertEqual(self.shoot(bytes(7) + b"\x60", 116), [0])     # SVD, 80
        self.assertEqual(self.shoot(bytes(7) + b"\x70", 114), [0])     # PSG-1, 84

    def test_one_knife_hit_breaks_a_window(self):
        self.assertEqual(self.shoot(bytes(7) + b"\x60", 196), [0])     # knife
        self.assertEqual(self.shoot(bytes(7) + b"\x50", 0), [0])       # even a fist

    def test_kind_51_still_starts_at_100(self):
        self.assertEqual(self.shoot(bytes(7) + b"\x51", 1), [67, 34, 1, 0])

    def test_window_breaks_after_a_few_rifle_hits(self):
        login_flow._STATIC.clear()
        key = bytes(7) + b"\x60"
        hit = b"\x9d" + struct.pack("<I", 1) + key + struct.pack("<H", 1) + bytes(24)   # AK-12
        hps = []
        for _ in range(4):
            out = login_flow.static_hit(hit)
            if not out:
                break
            hps.append(round(struct.unpack_from("<f", out[0], 9)[0]))
        self.assertEqual(hps, [38, 5, 0])                    # an AR: three shots
        self.assertEqual(login_flow.static_hit(hit), [])     # broken: nothing more


class BrokenObjectsForLateJoiners(unittest.TestCase):
    """Oct 24, Paloo: windows broken before a player joined stood whole on
    their screen, and their hits on them got no answer."""

    def setUp(self):
        import time as _time
        saved = dict(login_flow._MATCH_INFO)
        self.addCleanup(lambda: (login_flow._MATCH_INFO.clear(), login_flow._MATCH_INFO.update(saved)))
        login_flow._MATCH_INFO["started_at"] = _time.monotonic()
        login_flow._STATIC.clear()

    def hit(self, key):
        return b"\x9d" + struct.pack("<I", 1) + key + struct.pack("<H", 1) + bytes(24)

    def test_join_state_lists_every_object_shot_at(self):
        broken, cracked = bytes(7) + b"\x70", bytes(6) + b"\x01\x60"
        for _ in range(4):
            login_flow.static_hit(self.hit(broken))
        login_flow.static_hit(self.hit(cracked))
        out = login_flow.breakables_state()
        self.assertEqual(len(out), 1)
        m = out[0]
        self.assertEqual((m[0], (len(m) - 1) % 16, (len(m) - 1) // 16), (0x9D, 0, 2))
        got = {m[1 + 16 * i:9 + 16 * i]: round(struct.unpack_from("<f", m, 9 + 16 * i)[0])
               for i in range(2)}
        self.assertEqual(got, {broken: 0, cracked: 38})

    def test_many_objects_go_in_batches(self):
        for n in range(30):
            login_flow.static_hit(self.hit(bytes([0, 0, 0, 0, 0, n, 0, 0x51])))
        out = login_flow.breakables_state()
        self.assertEqual([(len(m) - 1) // 16 for m in out], [25, 5])

    def test_a_new_match_starts_whole(self):
        login_flow.static_hit(self.hit(bytes(7) + b"\x70"))
        login_flow._MATCH_INFO["started_at"] += 1
        self.assertEqual(login_flow.breakables_state(), [])

    def test_a_late_joiner_gets_them_at_the_round_start(self):
        import time as _time
        first, late = FakeSession(b"Q" * 16, 4), FakeSession(b"L" * 16, 5)
        other = matchstate.Player(first.launch_id, 4, "q", matchstate.FIRST_ENTITY + 0x10, 0, first)
        matchstate.MATCH.players[first.launch_id] = other
        login_flow._round_clock[first.launch_id] = _time.monotonic() - 60
        login_flow._match_mode[first.launch_id] = 1
        login_flow._match_mode[late.launch_id] = 1
        self.addCleanup(lambda: [d.pop(k, None) for d in (login_flow._round_clock, login_flow._match_mode)
                                 for k in (first.launch_id, late.launch_id)])
        self.addCleanup(matchstate.MATCH.players.pop, first.launch_id, None)
        self.addCleanup(login_flow._round_started.discard, late.launch_id)
        key = bytes(7) + b"\x70"
        for _ in range(4):
            login_flow.static_hit(self.hit(key))
        out = login_flow.round_start(late)
        self.assertEqual(out[-1][:9], b"\x9d" + key)
        self.assertEqual(struct.unpack_from("<f", out[-1], 9)[0], 0.0)

    def test_a_hit_on_a_broken_object_is_answered_to_the_shooter(self):
        key = bytes(7) + b"\x70"
        self.assertEqual(login_flow.static_hit_again(self.hit(key)), [])   # never hit: nothing
        for _ in range(4):
            login_flow.static_hit(self.hit(key))
        self.assertEqual(login_flow.static_hit(self.hit(key)), [])
        again = login_flow.static_hit_again(self.hit(key))
        self.assertEqual(again[0][:9], b"\x9d" + key)
        self.assertEqual(struct.unpack_from("<f", again[0], 9)[0], 0.0)


class QueueDuringAMatch(unittest.TestCase):
    """Oct 22: queueing SND while a TDM ran gave an SND room, then the TDM."""

    def test_room_takes_the_running_mode(self):
        import time as _time
        saved = dict(login_flow._MATCH_INFO)
        self.addCleanup(lambda: (login_flow._MATCH_INFO.clear(), login_flow._MATCH_INFO.update(saved)))
        matchstate.MATCH.players.clear()
        login_flow._MATCH_INFO.clear()
        login_flow._MATCH_INFO.update(map=1001, mode=1, started_at=_time.monotonic(), starter=b"A" * 16)
        s = FakeSession(b"B" * 16, 9)
        settings = login_flow.match_settings
        self.addCleanup(setattr, login_flow, "match_settings", settings)
        login_flow.match_settings = lambda: dict(settings(), other_mode_wait=False)
        out = login_flow.quick_match_enter_room(s, bytes.fromhex("4100010501000000036e6165"))
        room = next(m for m in out if m[0] == 0x41)
        self.assertEqual(room[7], 1)              # TDM, not the SND that was asked for
        self.assertEqual(login_flow._match_mode[s.launch_id], 1)

    def test_room_keeps_a_ticked_mode(self):
        # (Dec 11: put players into the running match whatever modes they ticked) with other_mode_wait
        # (default) the room keeps the searched mode and waits; a running mode that was ticked is still joined
        import time as _time
        saved = dict(login_flow._MATCH_INFO)
        self.addCleanup(lambda: (login_flow._MATCH_INFO.clear(), login_flow._MATCH_INFO.update(saved)))
        matchstate.MATCH.players.clear()
        login_flow._MATCH_INFO.clear()
        login_flow._MATCH_INFO.update(map=1001, mode=1, started_at=_time.monotonic(), starter=b"A" * 16)
        s = FakeSession(b"C" * 16, 10)
        out = login_flow.quick_match_enter_room(s, bytes.fromhex("4100010501000000036e6165"))
        room = next(m for m in out if m[0] == 0x41)
        self.assertEqual(room[7], 5)              # the Search and Destroy that was ticked
        self.assertEqual(login_flow._match_mode[s.launch_id], 5)
