# SPDX-License-Identifier: AGPL-3.0-only
"""Cyborg (mode 54, cyborg.py): the infection rules of gamemode_cyb.lua and
the messages login_flow sends for them."""

from pathlib import Path
import struct
import sys
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sightline_dev.testpaths import REPLAY_17 as _REPLAY_17  # noqa: E402

from ironsight_retail.protocol import Frame  # noqa: E402
from sightline_dev import cyborg as cy  # noqa: E402
from sightline_dev import login_flow, matchstate  # noqa: E402

REPLAY = Path(_REPLAY_17)
A, B, C = ("pid", 901), ("pid", 902), ("pid", 903)


class Rules(unittest.TestCase):
    def setUp(self):
        cy.reset(True)
        self.addCleanup(cy.reset)

    def test_the_first_cyborg_comes_15_s_after_the_round_start(self):
        self.assertFalse(cy.first_due(100.0, None))
        self.assertFalse(cy.first_due(114.9, 100.0))
        self.assertTrue(cy.first_due(115.0, 100.0))
        self.assertEqual(cy.turn(A, 115.0), cy.ROLE_FIRST)
        self.assertFalse(cy.first_due(200.0, 100.0))                # only one first
        self.assertEqual(cy.team_of(A), cy.CYBORG)
        self.assertEqual(cy.team_of(B), cy.HUMAN)

    def test_a_human_dying_before_the_first_cyborg_stays_human(self):
        self.assertEqual(cy.on_human_death(B, 3, 0, 110.0), "stay")
        self.assertFalse(cy.is_cyborg(B))

    def test_humans_who_die_join_the_cyborgs_and_the_role_moves_on(self):
        cy.first_due(115.0, 100.0)
        cy.turn(A, 115.0)
        # the cyborgs were just the first one: NAF's role is cyborg_s from now on
        self.assertEqual(cy.on_human_death(B, 2, 1, 120.0), "turn")
        self.assertEqual(cy.role_of(B), cy.ROLE_CYBORG)
        self.assertEqual(cy.role_of(A), cy.ROLE_FIRST)               # until A's next life
        self.assertEqual(cy.respawn_role(A), cy.ROLE_CYBORG)
        self.assertIsNone(cy.respawn_role(C))                        # a human has no cyborg role
        self.assertTrue(cy.take_changed(B))                          # B's next life is the side change
        self.assertFalse(cy.take_changed(B))

    def test_the_first_cyborg_comes_back_a_normal_one(self):
        """Nov 15, a player: a report (the script keeps cyborg_h until the first human turns)."""
        cy.first_due(115.0, 100.0)
        cy.turn(A, 115.0)
        self.assertEqual(cy.respawn_role(A), cy.ROLE_FIRST)            # the life it turns with
        self.assertTrue(cy.take_changed(A))
        self.assertEqual(cy.respawn_role(A), cy.ROLE_CYBORG)           # back after dying: a normal one
        cy.S["roles"][A] = cy.ROLE_FIRST
        cy.S["first_back_normal"] = False
        self.assertEqual(cy.respawn_role(A), cy.ROLE_FIRST)

    def test_the_last_human_down_ends_it_for_the_cyborgs(self):
        cy.first_due(115.0, 100.0)
        cy.turn(A, 115.0)
        self.assertEqual(cy.on_human_death(B, 1, 1, 130.0), "win")
        self.assertTrue(cy.decided())
        self.assertEqual(cy.scores(), {cy.CYBORG: 1, cy.HUMAN: 0})
        # Nov 13, a player: the last human stays human and loses (the lua only
        # finishes the game); turned, their end screen said Victory
        self.assertFalse(cy.is_cyborg(B))
        self.assertEqual(cy.team_of(B), cy.HUMAN)

    def test_at_the_clock_a_living_human_wins_it(self):
        self.assertEqual(cy.at_time(1), cy.HUMAN)
        self.assertEqual(cy.scores(), {cy.HUMAN: 1, cy.CYBORG: 0})
        cy.reset(True)
        self.assertEqual(cy.at_time(0), cy.CYBORG)

    def test_the_first_cyborg_leaving_early_starts_the_countdown_again(self):
        cy.first_due(115.0, 100.0)
        cy.turn(A, 115.0)
        self.assertIsNone(cy.check(118.0, 3, 0))                     # within its 5 s
        self.assertEqual(cy.check(121.0, 3, 0), "reset")
        self.assertFalse(cy.first_due(130.0, None))
        self.assertTrue(cy.first_due(136.0, None))                   # 15 s from the reset

    def test_no_cyborg_left_after_the_window_is_the_humans_win(self):
        cy.first_due(115.0, 100.0)
        cy.turn(A, 115.0)
        self.assertIsNone(cy.check(170.0, 3, 1))
        self.assertEqual(cy.check(176.0, 3, 0), "humans")
        self.assertEqual(cy.scores()[cy.HUMAN], 1)

    def test_no_human_left_is_the_cyborgs_win(self):
        cy.first_due(115.0, 100.0)
        cy.turn(A, 115.0)
        self.assertIsNone(cy.check(117.0, 0, 1))                     # 3 s after the 15 s first
        self.assertEqual(cy.check(118.0, 0, 1), "cyborgs")

    def test_the_countdown_to_the_first_cyborg(self):
        self.assertIsNone(cy.seconds_to_first(100.0))               # no round yet
        cy.first_due(100.0, 100.0)
        self.assertEqual(cy.seconds_to_first(100.0), 15)
        self.assertEqual(cy.seconds_to_first(100.2), 15)
        self.assertEqual(cy.seconds_to_first(101.0), 14)
        self.assertEqual(cy.seconds_to_first(114.5), 1)
        cy.turn(A, 115.0)
        self.assertEqual(cy.seconds_to_first(115.1), 0)

    def test_the_countdown_goes_out_every_half_second(self):
        """Nov 14, a player's report. The HUD hides the number
        900 ms after each one, and the script sent one every 500 ms (as
        before, with cyborg_countdown_hold off)."""
        sent = []
        saved = login_flow._broadcast, login_flow.match_settings
        self.addCleanup(lambda: (setattr(login_flow, "_broadcast", saved[0]),
                                 setattr(login_flow, "match_settings", saved[1])))
        login_flow._broadcast = sent.extend
        login_flow.match_settings = lambda: {"cyborg_countdown_hold": False}
        cy.first_due(100.0, 100.0)
        for t in (100.0, 100.2, 100.5, 101.0, 101.5, 101.6):
            login_flow._cyborg_countdown(t)
        self.assertEqual([struct.unpack_from("<I", m, 2)[0] for m in sent], [15, 15, 14, 14])
        cy.turn(A, 115.0)
        sent.clear()
        for t in (115.1, 115.6, 116.1):
            login_flow._cyborg_countdown(t)
        self.assertEqual([struct.unpack_from("<I", m, 2)[0] for m in sent], [0])   # the 0 goes out once

    def test_the_countdown_goes_out_again_as_the_hud_hides_it(self):
        """Nov 15, a player's report. SetCount
        starts its 900 ms hide only when none is pending, so a number within
        it changes nothing: the next one goes out just after the hide, and
        once 150 ms into each window in case the first came early."""
        sent = []
        saved = login_flow._broadcast, login_flow.match_settings
        self.addCleanup(lambda: (setattr(login_flow, "_broadcast", saved[0]),
                                 setattr(login_flow, "match_settings", saved[1])))
        login_flow._broadcast = lambda msgs: sent.extend((round(t, 2), struct.unpack_from("<I", m, 2)[0]) for m in msgs)
        login_flow.match_settings = lambda: {}
        cy.first_due(100.0, 100.0)
        for i in range(0, 200):                       # a tick every 10 ms for 2 s
            t = 100.0 + i / 100
            login_flow._cyborg_countdown(t)
        want = [(100.0, 15), (100.15, 15), (100.93, 15), (101.0, 14), (101.08, 14), (101.86, 14)]
        self.assertEqual([v for _t, v in sent], [v for _t, v in want])     # (102.0 is the next number)
        for (t, _v), (w, _x) in zip(sent, want):
            self.assertAlmostEqual(t, w, delta=0.011)                     # (to the 10 ms tick)
        # no gap: after each send that started a window, another within 0.93 s
        starts = [100.0, 100.93, 101.86]
        for a, b in zip(starts, starts[1:]):
            self.assertLessEqual(b - a, login_flow.COUNTDOWN_HUD_HIDE_S + login_flow.COUNTDOWN_REARM_S + 0.011)
        cy.turn(A, 115.0)
        sent.clear()
        for t in (115.1, 115.6, 116.1, 117.0):
            login_flow._cyborg_countdown(t)
        self.assertEqual([v for _t, v in sent], [0])                      # the 0 goes out once

    def test_off_means_nothing_happens(self):
        cy.reset(False)
        self.assertFalse(cy.first_due(500.0, 0.0))
        self.assertEqual(cy.on_human_death(B, 1, 1, 500.0), "stay")
        self.assertIsNone(cy.check(500.0, 0, 0))


class Block(unittest.TestCase):
    def tail(self):
        return bytes(33) + bytes([0]) + b"\x00"

    def test_the_heavy_cyborgs_block(self):
        w = [None] * 13
        w[0] = [(101, 1001, 5), 1, [None] * 5]
        w[9] = [(0, 0xFFFF, 0), 0, []]
        d = {"head": 0, "char": (1, 2, 3), "weapons": w, "drones": [(1, 2, 3)] * 3, "tail": self.tail()}
        out = login_flow._cyborg_block(d, cy.ROLE_FIRST)
        self.assertEqual(out["char"], (43, 0xFFFF, 0))
        guns = {i: x[0] for i, x in enumerate(out["weapons"]) if x}
        self.assertEqual(guns, {2: (227, 0xFFFF, 0), 3: (216, 0xFFFF, 0), 4: (199, 0xFFFF, 0), 9: (0, 0xFFFF, 0)})
        self.assertEqual(out["drones"], [None] * 3)
        t = out["tail"]
        self.assertEqual(struct.unpack_from("<f", t, 0)[0], 500.0)
        self.assertEqual(t[33:34 + 8], b"\x08cyborg_h")
        self.assertEqual(t[-1], 4)                                   # slot 4 held

    def test_the_fast_cyborgs_block(self):
        d = {"head": 0, "char": None, "weapons": [None] * 13, "drones": [], "tail": self.tail()}
        out = login_flow._cyborg_block(d, cy.ROLE_CYBORG)
        self.assertEqual(out["char"], (42, 0xFFFF, 0))
        self.assertEqual({i: x[0][0] for i, x in enumerate(out["weapons"]) if x}, {2: 226, 4: 197, 9: 0})
        self.assertEqual(struct.unpack_from("<f", out["tail"], 0)[0], 80.0)


class EndScore(unittest.TestCase):
    """Nov 15, a player: a report (Cyborg 0, Human 0): UpdateTeamScore 3e with the winners' 1, once,
    when the round is decided (login_flow._cyborg_score_msgs)."""
    def setUp(self):
        cy.reset(True)
        self.addCleanup(cy.reset)

    def test_once_when_decided(self):
        self.assertEqual(login_flow._cyborg_score_msgs(), [])          # still running
        cy.first_due(115.0, 100.0)
        cy.turn(A, 115.0)
        cy.on_human_death(B, 1, 1, 130.0)                                # the last human: cyborgs win
        out = login_flow._cyborg_score_msgs()
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0][:5], b"\x3e\x01\x00\x26\x00")
        self.assertEqual(struct.unpack_from("<II", out[0], 5), (1, 0))    # NAF (the cyborgs) 1, EDEN 0
        self.assertEqual(login_flow._cyborg_score_msgs(), [])           # once

    def test_humans_at_the_clock(self):
        cy.at_time(2)
        out = login_flow._cyborg_score_msgs()
        self.assertEqual(struct.unpack_from("<II", out[0], 5), (0, 1))

    def test_setting_off(self):
        saved = login_flow.match_settings
        self.addCleanup(setattr, login_flow, "match_settings", saved)
        login_flow.match_settings = lambda: dict(saved(), cyborg_end_score=False)
        cy.at_time(2)
        self.assertEqual(login_flow._cyborg_score_msgs(), [])


class HumanKit(unittest.TestCase):
    """The first official Cyborg recordings: the humans' role has no
    guns (mod_human: Claymore, Claw Knife); they arm from the round's loot."""

    def test_the_humans_block(self):
        w = [None] * 13
        w[0] = [(101, 1001, 5), 1, [None] * 5]
        w[9] = [(0, 0xFFFF, 0), 0, []]
        d = {"head": 0, "char": (2001, 6501, 7), "weapons": w, "drones": [(1, 2, 3)] * 3,
             "tail": bytes(33) + bytes([0]) + b"\x00"}
        out = login_flow._cyborg_block(d, cy.ROLE_HUMAN)
        self.assertEqual(out["char"], (2001, 6501, 7))                # their own character
        self.assertEqual({i: x[0][0] for i, x in enumerate(out["weapons"]) if x}, {2: 225, 4: 197, 9: 0})
        self.assertEqual(out["drones"], [(17, 0xFFFF, 0), (19, 0xFFFF, 0), (35, 0xFFFF, 0)])   # Firefly, Storm Shield, Hydra
        self.assertEqual(struct.unpack_from("<f", out["tail"], 0)[0], 100.0)
        self.assertIn(b"\x09mod_human", out["tail"])

    def test_a_human_keeps_the_loadouts_own_knife(self):
        """Nov 15, a player's report"""
        knife = next(g for g, v in login_flow.bots.GUNS.items() if v.get("type") == "melee" and g != 197)
        w = [None] * 13
        w[4] = [(knife, 4123, 77), 1, [None] * 5]
        w[9] = [(0, 0xFFFF, 0), 0, []]
        d = {"head": 0, "char": (2001, 6501, 7), "weapons": w, "drones": [], "tail": bytes(33) + bytes([0]) + b"\x00"}
        out = login_flow._cyborg_block(d, cy.ROLE_HUMAN)
        self.assertEqual(out["weapons"][4], [(knife, 4123, 77), 1, [None] * 5])
        self.assertEqual(out["weapons"][2][0][0], 225)
        # a cyborg still gets its claws
        self.assertEqual(login_flow._cyborg_block(d, cy.ROLE_CYBORG)["weapons"][4][0][0], 197)
        # the setting off: the Claw Knife
        saved = login_flow.match_settings
        self.addCleanup(setattr, login_flow, "match_settings", saved)
        login_flow.match_settings = lambda: dict(saved(), cyborg_own_melee=False)
        self.assertEqual(login_flow._cyborg_block(d, cy.ROLE_HUMAN)["weapons"][4][0][0], 197)

    def test_the_fast_cyborg_keeps_the_knife_with_the_setting(self):
        """Dec 24, a tester: the loadout's knife as a cyborg too, the axe only for the big one."""
        knife = next(g for g, v in login_flow.bots.GUNS.items() if v.get("type") == "melee" and g not in (197, 199))
        w = [None] * 13
        w[4] = [(knife, 4123, 77), 0, []]
        d = {"head": 0, "char": (2001, 6501, 7), "weapons": w, "drones": [], "tail": bytes(33) + bytes([0]) + b"\x00"}
        saved = login_flow.match_settings
        self.addCleanup(setattr, login_flow, "match_settings", saved)
        login_flow.match_settings = lambda: dict(saved(), cyborg_keeps_knife=True)
        fast = login_flow._cyborg_block(d, cy.ROLE_CYBORG)
        self.assertEqual(fast["weapons"][4], [(knife, 4123, 77), 0, []])
        self.assertEqual((fast["char"][0], fast["weapons"][2][0][0]), (42, 226))
        self.assertEqual(login_flow._cyborg_block(d, cy.ROLE_FIRST)["weapons"][4][0][0], 199)
        w[4] = None                                          # none in the loadout: the Claw Knife
        self.assertEqual(login_flow._cyborg_block(d, cy.ROLE_CYBORG)["weapons"][4][0][0], 197)

    def test_a_turned_player_wears_no_outfit_over_the_cyborg(self):
        """Dec 24, a tester's report: the block kept the player's own
        ten pieces, which the game puts on the cyborg."""
        own = [(2005 + i, 6000 + i, 9 + i) for i in range(10)]
        d = {"head": 0, "char": (1001, 6501, 7), "gear": list(own), "weapons": [None] * 13, "drones": [],
             "tail": bytes(33) + bytes([0]) + b"\x00"}
        for role in (cy.ROLE_FIRST, cy.ROLE_CYBORG):
            self.assertEqual(login_flow._cyborg_block(d, role)["gear"], [None] * 10)
        self.assertEqual(login_flow._cyborg_block(d, cy.ROLE_HUMAN)["gear"], own)
        self.assertEqual(d["gear"], own)                     # the loadout itself stays

    def test_the_loot(self):
        sent = []
        saved = (login_flow._broadcast, login_flow._log_event, dict(login_flow.bots._NAV))
        self.addCleanup(lambda: (setattr(login_flow, "_broadcast", saved[0]),
                                 setattr(login_flow, "_log_event", saved[1]),
                                 login_flow.bots._NAV.clear(), login_flow.bots._NAV.update(saved[2])))
        login_flow._broadcast = sent.extend
        login_flow._log_event = lambda *a, **k: None
        login_flow.bots._NAV.clear()
        login_flow.bots._NAV["nodes"] = [[i * 300, 0, (i % 7) * 300] for i in range(200)]
        login_flow._cyborg_loot(8)
        guns = [m for m in sent if m[:2] == b"\xb1\x00"]
        items = [struct.unpack_from("<H", m, 2)[0] for m in sent if m[:2] == b"\xb1\x06"]
        self.assertEqual(len(guns), 24)                               # 3 a human
        self.assertEqual(len(items), 32 + 24 + 4)                     # 4 magazines and 3 grenades a human, 4 sights
        self.assertTrue(set(items) <= set(cy.LOOT_MAG_ITEMS) | set(cy.LOOT_NADES) | set(cy.LOOT_SIGHTS))
        self.assertTrue(set(items) & set(cy.LOOT_NADES))
        self.assertEqual(len([i for i in items if i in cy.LOOT_SIGHTS]), 4)   # official: 5-8 a match
        # what's picked up answers like a kill drop's magazines
        obj = struct.unpack_from("<I", sent[-1], 14)[0]
        self.assertEqual(login_flow.bots.pickup_drop(77, b"\xb3" + struct.pack("<I", obj)),
                         [b"\xb4" + struct.pack("<II", 77, obj)])

    def test_the_loot_without_sights(self):
        sent = []
        saved = (login_flow._broadcast, login_flow._log_event, dict(login_flow.bots._NAV), login_flow.match_settings)
        self.addCleanup(lambda: (setattr(login_flow, "_broadcast", saved[0]),
                                 setattr(login_flow, "_log_event", saved[1]),
                                 login_flow.bots._NAV.clear(), login_flow.bots._NAV.update(saved[2]),
                                 setattr(login_flow, "match_settings", saved[3])))
        login_flow._broadcast = sent.extend
        login_flow._log_event = lambda *a, **k: None
        login_flow.match_settings = lambda: dict(saved[3](), cyborg_loot_sights=False)
        login_flow.bots._NAV.clear()
        login_flow.bots._NAV["nodes"] = [[i * 300, 0, (i % 7) * 300] for i in range(200)]
        login_flow._cyborg_loot(12)
        items = [struct.unpack_from("<H", m, 2)[0] for m in sent if m[:2] == b"\xb1\x06"]
        self.assertEqual(len(items), 48 + 36)
        self.assertFalse(set(items) & set(cy.LOOT_SIGHTS))


class FakeSession:
    def __init__(self, launch_id, account_id):
        self.launch_id, self.account_id = launch_id, account_id
        self.pushed = []
        self.push = self.pushed.append


@unittest.skipUnless(REPLAY.exists(), "needs the recorded replay")
class InTheMatch(unittest.TestCase):
    def setUp(self):
        login_flow.REPLAY_PATH = str(REPLAY)
        settings = login_flow.match_settings
        self.addCleanup(setattr, login_flow, "match_settings", settings)
        login_flow.match_settings = lambda: dict(settings(), cyborg_infection=True, raw_modes=True)
        matchstate.MATCH.players.clear()
        self.addCleanup(matchstate.MATCH.players.clear)
        self.addCleanup(cy.reset)
        saved = {k: login_flow.bots._STATE.get(k) for k in ("finished", "live_at")}
        saved_bots = dict(login_flow.bots._STATE["bots"])
        saved_info = dict(login_flow._MATCH_INFO)
        saved_timers = list(login_flow.bots._STATE["timers"])
        b = login_flow.bots
        saved_rules = (b.PLAYER_RESPAWN_SECONDS, b.BOT_RESPAWN_SECONDS, b.SPAWN_PROTECT_SECONDS,
                       b.RESPAWN_DELAY_SECONDS, b._STATE.get("no_regen"))
        login_flow._MATCH_INFO.clear()           # no match of an earlier test still "loading"

        def restore():
            for k, v in saved.items():
                if v is None:
                    login_flow.bots._STATE.pop(k, None)
                else:
                    login_flow.bots._STATE[k] = v
            # no bots of this match left for the tests after it
            login_flow.bots._STATE["bots"].clear()
            login_flow.bots._STATE["bots"].update(saved_bots)
            login_flow.bots._PLAYERS.clear()
            for t in (login_flow._round_clock, login_flow._round_started):
                t.clear()
            login_flow._MATCH_INFO.clear()
            login_flow._MATCH_INFO.update(saved_info)
            login_flow.bots._STATE["timers"][:] = saved_timers      # no timer of this match fires later
            (b.PLAYER_RESPAWN_SECONDS, b.BOT_RESPAWN_SECONDS, b.SPAWN_PROTECT_SECONDS,
             b.RESPAWN_DELAY_SECONDS, b._STATE["no_regen"]) = saved_rules       # the mode's rules
        self.addCleanup(restore)
        login_flow.bots._PLAYERS.clear()
        login_flow.bots._STATE["finished"] = False
        for t in (login_flow._round_clock, login_flow._round_started):
            t.clear()
        self.handler = login_flow.make_login_handler(None)
        self.a = FakeSession(b"Y" * 16, 21)
        self.b = FakeSession(b"Z" * 16, 22)
        for s in (self.a, self.b):
            login_flow._match_mode[s.launch_id] = cy.MODE
            self.addCleanup(login_flow._match_mode.pop, s.launch_id, None)
        self.out_a = list(self.handler(self.a, Frame(0, bytes.fromhex("770000000000000000370000000000"))))
        self.out_b = list(self.handler(self.b, Frame(0, bytes.fromhex("770000000000000000370000000000"))))
        self.pa = matchstate.MATCH.by_launch(self.a.launch_id)
        self.pb = matchstate.MATCH.by_launch(self.b.launch_id)

    def test_everyone_starts_a_human_on_eden(self):
        self.assertTrue(cy.active())
        self.assertEqual(login_flow.player_team(self.pa), cy.HUMAN)
        self.assertEqual(login_flow.player_team(self.pb), cy.HUMAN)
        bots = login_flow.bots._STATE["bots"]
        self.assertTrue(bots)
        self.assertEqual({b["team"] for b in bots.values()}, {cy.HUMAN})

    def test_the_first_cyborg_turns_where_they_stand(self):
        # no bots: one of the two players is picked
        login_flow.bots._STATE["bots"].clear()
        login_flow.bots._STATE["live_at"] = time.monotonic() - 16.0
        cy.S["checked"] = 0.0
        self.a.pushed.clear()
        self.b.pushed.clear()
        login_flow._cyborg_tick()
        turned = [p for p in (self.pa, self.pb) if login_flow.player_team(p) == cy.CYBORG]
        self.assertEqual(len(turned), 1)
        me, other = (self.a, self.b) if turned[0] is self.pa else (self.b, self.a)
        mine = [m for msgs in me.pushed for m in (msgs if isinstance(msgs, list) else [msgs])]
        ops = [m[:1] for m in mine if isinstance(m, (bytes, bytearray))]
        self.assertIn(b"\xbc", ops)                                   # the side change to that player
        self.assertNotIn(b"\x8d", ops)
        bc = next(m for m in mine if isinstance(m, (bytes, bytearray)) and m[:1] == b"\xbc")
        d, _end = login_flow.parse_loadout_block(bc, 8)
        self.assertEqual(d["head"], cy.CYBORG)
        self.assertEqual(d["char"][0], 43)
        self.assertIn(b"cyborg_h", bc)
        theirs = [m for msgs in other.pushed for m in (msgs if isinstance(msgs, list) else [msgs])]
        self.assertIn(b"\xf9\x02" + struct.pack("<I", 0), theirs)     # the HUD's countdown ends
        bd = next(m for m in theirs if isinstance(m, (bytes, bytearray)) and m[:1] == b"\xbd")
        self.assertEqual(bd[10], cy.CYBORG)                           # the block's team byte
        hp = login_flow.bots._PLAYERS[turned[0].entity]["hp"]
        self.assertEqual(hp, 500.0)

    def test_no_loot_for_a_cyborg(self):
        """Nov 15, a player's report: a cyborg's game isn't sent guns and items on the ground, and
        a human turning gets those already there taken out."""
        lb = login_flow.bots
        gun = lb.place_weapon(2, (0.0, 0.0, 0.0))
        item = lb.place_item(7016, (0.0, 0.0, 0.0))
        g_obj, i_obj = struct.unpack_from("<I", gun, 2 + 13)[0], struct.unpack_from("<I", item, 14)[0]
        self.addCleanup(lb._WEAPON_DROPS.pop, g_obj, None)
        self.addCleanup(lb._DROPS.pop, i_obj, None)
        cy.turn(("pid", self.pa.account_id), time.monotonic())
        msgs = [gun, item, b"\xb4" + bytes(8), b"\xb1\x03" + bytes(10)]
        self.assertEqual(login_flow._match_msgs_for(self.a.launch_id, msgs), msgs[2:])     # a cyborg
        self.assertEqual(login_flow._match_msgs_for(self.b.launch_id, msgs), msgs)         # a human
        out = login_flow._cyborg_loot_out()
        self.assertIn(b"\xb8" + struct.pack("<IBI", g_obj, 0, 0), out)
        self.assertIn(b"\xb8" + struct.pack("<IBI", i_obj, 6, 0), out)

    def test_a_human_still_alive_at_the_clock_wins_even_on_their_end_screen(self):
        """Nov 28, a player's report: the first player to reach the end screen was
        left out of the humans alive, and the result was fixed as a cyborg win."""
        login_flow.bots._STATE["bots"].clear()
        login_flow.bots._STATE["live_at"] = time.monotonic() - 16.0
        cy.S["checked"] = 0.0
        login_flow._cyborg_tick()
        human = next(p for p in (self.pa, self.pb) if login_flow.player_team(p) == cy.HUMAN)
        login_flow.bots._STATE["finished"] = True
        login_flow._finished.add(human.launch_id)
        self.addCleanup(login_flow._finished.discard, human.launch_id)
        sc = login_flow._team_scores(cy.MODE)
        self.assertEqual(sc, {cy.HUMAN: 1, cy.CYBORG: 0})

    def test_the_last_human_killed_ends_the_match_for_the_cyborgs(self):
        login_flow.bots._STATE["bots"].clear()
        login_flow.bots._STATE["live_at"] = time.monotonic() - 16.0
        cy.S["checked"] = 0.0
        login_flow._cyborg_tick()
        cyb = next(p for p in (self.pa, self.pb) if login_flow.player_team(p) == cy.CYBORG)
        hum = self.pb if cyb is self.pa else self.pa
        with login_flow.bots._STATE["lock"]:
            login_flow.bots._PLAYERS[hum.entity].update(protected_until=0, dead=False, hp=100.0)
            login_flow.damage_real_player(hum, cyb.entity, cy.CYBORG, 199, 1000.0, lambda shown: b"\xbf")
        self.assertTrue(cy.decided())
        self.assertEqual(login_flow.player_team(hum), cy.HUMAN)     # loses with the humans (Nov 13)
        self.assertTrue(login_flow._score_reached(cy.MODE))
        self.assertEqual(login_flow._team_scores(cy.MODE), {cy.CYBORG: 1, cy.HUMAN: 0})

    def test_a_bot_turned_fights_with_its_axe_on_naf(self):
        bots = login_flow.bots._STATE["bots"]
        ent = next(iter(bots))
        key = login_flow.bots._stat_key(ent)
        self.a.pushed.clear()
        login_flow._cyborg_turn_now("bot", ent, key)
        new = next(e for e, b in bots.items() if login_flow.bots._stat_key(e) == key)
        b = bots[new]
        self.assertEqual(b["team"], cy.CYBORG)
        self.assertTrue(b["melee_only"])
        self.assertEqual(b["hp"], 500.0)
        self.assertEqual(b["block"][0], cy.CYBORG)
        self.assertIn(b"cyborg_h", b["block"])
        sent = [m for msgs in self.a.pushed for m in (msgs if isinstance(msgs, list) else [msgs])]
        bd = next(m for m in sent if isinstance(m, (bytes, bytearray)) and m[:1] == b"\xbd")
        self.assertEqual(struct.unpack_from("<I", bd, 6)[0], new)
        self.assertEqual(bd[10], cy.CYBORG)
        self.assertEqual(login_flow.bots._knife_weapon(new), 199)    # the Tactical Axe in the kill feed

    def test_a_bots_fast_cyborg_keeps_the_claws(self):
        """"cyborg_keeps_knife" is for the players: a bot fights with the Claw Knife it shows."""
        saved = login_flow.match_settings
        self.addCleanup(setattr, login_flow, "match_settings", saved)
        login_flow.match_settings = lambda: dict(saved(), cyborg_keeps_knife=True)
        bots = login_flow.bots._STATE["bots"]
        ent = next(iter(bots))
        key = login_flow.bots._stat_key(ent)
        cy.S["team_role"] = cy.ROLE_CYBORG
        login_flow._cyborg_turn_now("bot", ent, key)
        new = next(e for e, b in bots.items() if login_flow.bots._stat_key(e) == key)
        d, _end = login_flow.parse_loadout_block(bots[new]["block"], 0)
        self.assertEqual((d["char"][0], d["weapons"][4][0][0], bots[new]["gun"]), (42, 197, 197))

    def test_a_bot_turned_wears_the_cyborg_not_its_outfit(self):
        # Nov 12, a player's report
        bots = login_flow.bots._STATE["bots"]
        ent = next(iter(bots))
        key = login_flow.bots._stat_key(ent)
        login_flow._cyborg_turn_now("bot", ent, key)
        new = next(e for e, b in bots.items() if login_flow.bots._stat_key(e) == key)
        d, _end = login_flow.parse_loadout_block(bots[new]["block"], 0)
        self.assertEqual(d["char"][0], 43)
        self.assertTrue(d["gear"])
        self.assertTrue(all(g is None for g in d["gear"]))

    def test_everyone_starts_apart_not_in_one_heap(self):
        # gamemode_cyb.lua game_start_spawn_random = "true" (Nov 12:
        # everyone in one spot at the start)
        self.assertTrue(login_flow.bots._STATE.get("spread_start"))
        spots = [tuple(b["pos"]) for b in login_flow.bots._STATE["bots"].values() if b.get("pos")]
        self.assertGreater(len(spots), 3)
        self.assertEqual(len(set(spots)), len(spots))
        pool = login_flow.map_spawns(mode=cy.MODE)
        base = {tuple(int(v) for v in p) for p in pool["team_a"]}
        off_base = [s for s in spots if tuple(int(v) for v in s) not in base]
        self.assertTrue(off_base)                      # not all on EDEN's start points

    def test_scores_stay_0_0_while_it_runs(self):
        self.assertEqual(login_flow._team_scores(cy.MODE), {0: 0, 1: 0})
        self.assertFalse(login_flow._score_reached(cy.MODE))


if __name__ == "__main__":
    unittest.main()


class NoAmmoFromCyborgs(unittest.TestCase):
    """Nov 13, a player's report"""

    def setUp(self):
        cy.reset(True)
        self.addCleanup(cy.reset)
        bots = login_flow.bots._STATE["bots"]
        self.saved = dict(bots)
        self.addCleanup(lambda: (bots.clear(), bots.update(self.saved)))
        bots[0x7701] = {"team": cy.CYBORG, "pos": [0.0, 0.0, 0.0], "hp": 0}
        bots[0x7702] = {"team": cy.HUMAN, "pos": [100.0, 0.0, 0.0], "hp": 0}

    def test_a_cyborg_drops_nothing_a_human_does(self):
        self.assertEqual(login_flow.bots.kill_drop(0x7701, 0x7702), [])
        self.assertEqual(len(login_flow.bots.kill_drop(0x7702, 0x7701)), 1)

    def test_other_modes_unchanged(self):
        cy.reset()
        self.assertEqual(len(login_flow.bots.kill_drop(0x7701, 0x7702)), 1)
