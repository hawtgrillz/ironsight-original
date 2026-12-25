# SPDX-License-Identifier: AGPL-3.0-only
"""Search and Destroy: every way from a defuse to the next round (Dec 21, Dec 19)."""
from pathlib import Path
import struct
import sys
import threading
import time
from types import SimpleNamespace
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import login_flow  # noqa: E402
try:
    from quiet_pumps import setUpModule, tearDownModule  # noqa: E402,F401
except ImportError:
    from tests.quiet_pumps import setUpModule, tearDownModule  # noqa: E402,F401

snd, bots = login_flow.snd, login_flow.bots
DEFENDER, ATTACKER, SPECTATOR = 0x401, 0x402, 0x403
PID = {DEFENDER: 7001, ATTACKER: 7002, SPECTATOR: 7003, 0x404: 7004}


class P:
    def __init__(self, entity):
        self.entity = entity


def trig(name, pid, body=None):
    raw = name.encode()
    return b"\x98" + bytes([len(raw)]) + raw + struct.pack("<I", pid) + (body or snd.S.get("planted_body") or b"")


def names(msgs):
    return [m[2:2 + m[1]].decode() for m in msgs if m[:1] == b"\x98"]


class Case(unittest.TestCase):
    def setUp(self):
        saved = {k: bots._STATE.get(k) for k in ("bots", "live_at", "paused", "finished", "timers")}
        players, pids = dict(bots._PLAYERS), dict(bots._PIDS)

        def back():
            bots._STATE.update(saved)
            bots._PLAYERS.clear()
            bots._PLAYERS.update(players)
            bots._PIDS.clear()
            bots._PIDS.update(pids)
            snd.reset()
        self.addCleanup(back)
        for name, fn in (("_bomb_on_ground", lambda: False), ("_bot_plant", lambda now: [])):
            p = mock.patch.object(snd, name, fn)
            p.start()
            self.addCleanup(p.stop)
        bots._STATE.update(bots={}, live_at=0.0, paused=False, finished=False, timers=[])
        bots._PLAYERS.clear()
        bots._PIDS.clear()
        for ent, team in ((DEFENDER, 1), (ATTACKER, 0)):
            self.add(ent, team)
        self.players = [P(DEFENDER), P(ATTACKER)]
        self.revived = []
        snd._GUARD_NOTED.clear()
        snd.start_match(self.players, now=0.0)

    def add(self, ent, team):
        bots._PLAYERS[ent] = {"hp": 100, "team": team, "dead": False, "pos": [0, 0, 0]}
        bots._PIDS[ent] = PID[ent]

    def tick(self, now, revive=None):
        def back(ent, pos=None):
            self.revived.append(ent)
            return []
        return snd.tick(self.players, revive or back, lambda msgs: None, now)

    def plant(self, now=10.0, site="a"):
        body = snd.PLANT_FINISH_BODIES[site][4:]
        snd.on_trigger(trig("check_start_install_dem_" + site, PID[ATTACKER], body), now=now - 5.0)
        out = snd.on_trigger(trig("check_finish_install_dem_" + site, PID[ATTACKER], body), now=now)
        self.assertIn("install_dem_" + site, names(out))

    def defuse(self, now=20.0):
        snd.on_trigger(trig("check_start_defuse_bomb_a", PID[DEFENDER]), now=now - 7.0)
        return snd.on_trigger(trig("check_defuse_bomb_a", PID[DEFENDER]), now=now)

    def next_round_goes(self, ended, rnd=2):
        self.assertEqual(self.tick(ended + 5.9), [])
        out = self.tick(ended + 6.1)
        self.assertEqual(out[0], b"\x3b\x0b")
        self.assertIn(snd.BOMB_RESET, out)
        self.assertEqual((snd.S["phase"], snd.S["round"]), ("prepare", rnd))
        live = self.tick(ended + 7.7)
        self.assertEqual(live[0], b"\x3b\x0a")
        self.assertEqual(snd.S["phase"], "live")
        self.assertFalse(bots._STATE["paused"])


class NextRound(Case):
    def test_after_a_defuse(self):
        self.plant()
        out = self.defuse()
        self.assertEqual(sum(m[:1] == b"\xc6" for m in out), 1)
        self.assertEqual(snd.S["score"], {0: 0, 1: 1})
        self.next_round_goes(20.0)
        self.assertEqual(sorted(self.revived), [DEFENDER, ATTACKER])

    def test_with_a_spectator_in_the_match(self):
        self.add(SPECTATOR, bots.SPECTATOR_TEAM)
        self.players.append(P(SPECTATOR))
        self.plant()
        self.defuse()
        self.next_round_goes(20.0)
        self.assertEqual(sorted(self.revived), [DEFENDER, ATTACKER])

    def test_the_defuse_that_wins_the_match(self):
        snd.S["win"] = 1
        self.plant()
        self.defuse()
        got = []
        for k in range(1, 120):
            got += self.tick(20.0 + k * 0.1)
        self.assertEqual(got[-1], b"\x3b\x10")
        self.assertEqual(snd.S["phase"], "done")

    def test_defuser_shot_right_after(self):
        self.plant()
        self.defuse()
        bots._PLAYERS[DEFENDER]["dead"] = True
        self.assertEqual(self.tick(20.01), [])
        self.assertEqual(snd.S["score"], {0: 0, 1: 1})
        self.next_round_goes(20.0)

    def test_defuser_leaves_right_after(self):
        self.plant()
        self.defuse()
        bots._PLAYERS.pop(DEFENDER)
        self.players.pop(0)
        self.next_round_goes(20.0)

    def test_defuse_in_the_tick_the_bomb_goes_off(self):
        self.plant(now=10.0)
        out = []

        def late():           # the defuse lands while the round thread is inside its tick, the bomb's time up
            out.extend(self.defuse(now=50.0))
        with mock.patch.object(snd, "_roles", late):
            again = self.tick(50.1)
        self.assertEqual(sum(m[:1] == b"\xc6" for m in out + again), 1)
        self.assertEqual(sum(snd.S["score"].values()), 1)
        self.next_round_goes(50.0)

    def test_defuse_after_the_bomb_went_off(self):
        self.plant(now=10.0)
        self.assertIn("check_demolition_dem_a", names(self.tick(50.1)))
        self.assertEqual(self.defuse(now=50.2), [])
        self.assertEqual(snd.S["score"], {0: 1, 1: 0})
        self.next_round_goes(50.1)

    def test_a_defuse_on_a_network_thread_waits_for_the_tick(self):
        self.plant()
        inside, done = threading.Event(), []
        th = threading.Thread(target=lambda: (inside.wait(2), done.append(self.defuse(now=20.0))))

        def slow():
            inside.set()
            th.join(0.2)
            self.assertEqual(done, [])         # held back until this tick is over
        th.start()
        with mock.patch.object(snd, "_roles", slow):
            self.tick(20.0)
        th.join(2)
        self.assertEqual(sum(m[:1] == b"\xc6" for m in done[0]), 1)


class DefuseTooSoon(Case):
    """Dec 24: the player's game says when its defuse is done; one sooner than snd_defuse_min_s (4 s) after its start
    counts when that time is up."""
    settings: dict = {}

    def setUp(self):
        super().setUp()
        self.credited, real = [], snd._setting
        for obj, name, fn in ((snd, "_setting", lambda k, d: self.settings.get(k, d) if k == "snd_defuse_min_s" else real(k, d)),
                              (login_flow, "bomb_progress_of", lambda aid, payload: self.credited.append(aid))):
            p = mock.patch.object(obj, name, fn)
            p.start()
            self.addCleanup(p.stop)
        self.plant()

    def say(self, name, now, ent=DEFENDER):
        return names(snd.on_trigger(trig(name, PID[ent]), now=now))

    def seen(self, msgs):
        return [n for n in names(msgs) if "defuse" in n]

    def won(self):
        return snd.S["score"] == {0: 0, 1: 1}

    def test_at_once_counts_after_four_seconds(self):
        self.say("check_start_defuse_bomb_a", 12.0)
        self.assertEqual(self.say("check_defuse_bomb_a", 12.1), [])
        self.assertEqual(self.say("check_defuse_bomb_a", 12.2), [])            # said again: nothing more
        self.assertEqual(self.seen(self.tick(15.9)), [])
        out = self.tick(16.0)
        self.assertEqual(self.seen(out), ["defuse_bomb_a"])
        self.assertEqual(sum(m[:1] == b"\xc6" for m in out), 1)
        self.assertTrue(self.won())
        self.assertEqual(self.credited, [PID[DEFENDER]])
        self.next_round_goes(16.0)

    def test_without_a_start(self):
        self.assertEqual(self.say("check_defuse_bomb_a", 12.0), [])
        self.assertEqual(self.seen(self.tick(15.9)), [])
        self.assertEqual(self.seen(self.tick(16.1)), ["defuse_bomb_a"])

    def test_the_real_times_count_at_once(self):
        for took in (4.68, 4.9, 7.0):                       # official: 4.68 the shortest
            with self.subTest(took=took):
                self.say("check_start_defuse_bomb_a", 20.0)
                self.assertEqual(self.say("check_defuse_bomb_a", 20.0 + took), ["defuse_bomb_a"])
                self.assertEqual(self.credited, [])         # (snd_trigger counts it, as before)
                snd.start_match(self.players, now=0.0)
                self.plant()

    def test_dead_or_gone_before_the_time_is_up(self):
        self.say("check_start_defuse_bomb_a", 12.0)
        self.say("check_defuse_bomb_a", 12.1)
        self.add(0x404, 1)                                  # (a mate still alive: the round goes on)
        self.players.append(P(0x404))
        bots._PLAYERS[DEFENDER]["dead"] = True
        out = self.seen(self.tick(14.0)) + self.seen(self.tick(15.5)) + self.seen(self.tick(17.0))
        self.assertEqual(out, ["cancel_defuse_bomb_a"])     # the bomb is free again
        self.assertEqual(snd.S["phase"], "live")
        self.assertFalse(self.won())

    def test_a_new_try_counts_from_its_own_start(self):
        self.say("check_start_defuse_bomb_a", 12.0)
        self.say("check_cancel_defuse_bomb_a", 15.0)
        self.say("check_start_defuse_bomb_a", 17.0)
        self.assertEqual(self.say("check_defuse_bomb_a", 17.3), [])
        self.assertEqual(self.seen(self.tick(20.9)), [])
        self.assertEqual(self.seen(self.tick(21.0)), ["defuse_bomb_a"])

    def test_a_start_said_again_does_not_set_it_back(self):
        for now in (12.0, 13.0, 15.0, 18.9):
            self.say("check_start_defuse_bomb_a", now)
        self.assertEqual(self.say("check_defuse_bomb_a", 19.0), ["defuse_bomb_a"])

    def test_no_bot_starts_meanwhile_and_the_bomb_still_goes_off(self):
        self.say("check_start_defuse_bomb_a", 48.0)
        self.say("check_defuse_bomb_a", 48.1)
        self.assertEqual(snd.S["human_defuse"][0], struct.pack("<I", PID[DEFENDER]))
        self.assertIn("check_demolition_dem_a", names(self.tick(50.1)))
        self.assertFalse(self.won())
        self.assertIsNone(snd.S["early_defuse"])

    def test_off(self):
        self.settings = {"snd_defuse_min_s": 0}
        self.assertEqual(self.say("check_defuse_bomb_a", 12.0), ["defuse_bomb_a"])


class PlantTooSoon(Case):
    """The same for a plant: one sooner than snd_plant_min_s (2.8 s) after its start counts when that time is up."""
    least = None

    def setUp(self):
        super().setUp()
        self.credited, real = [], snd._setting
        for obj, name, fn in ((snd, "_setting", lambda k, d: self.least if k == "snd_plant_min_s" and self.least is not None else real(k, d)),
                              (login_flow, "bomb_progress_of", lambda aid, payload: self.credited.append(aid))):
            p = mock.patch.object(obj, name, fn)
            p.start()
            self.addCleanup(p.stop)
        self.add(0x404, 0)                                      # (a mate of the planter: the round goes on without them)
        self.players.append(P(0x404))

    def say(self, name, now, ent=ATTACKER):
        got = names(snd.on_trigger(trig(name + "_install_dem_a", PID[ent], snd.PLANT_FINISH_BODIES["a"][4:]), now=now))
        return [n for n in got if "install_dem" in n]

    def seen(self, now):
        return [n for n in names(self.tick(now)) if "install_dem" in n]

    def test_at_once_counts_after_its_time(self):
        self.say("check_start", 10.0)
        bots._PLAYERS[ATTACKER]["pos"] = [100, 0, 0]
        self.assertEqual(self.say("check_finish", 10.1), [])
        self.assertEqual(self.say("check_finish", 10.2), [])
        bots._PLAYERS[ATTACKER]["pos"] = [900, 0, 0]            # (walked on)
        self.assertEqual(self.seen(12.7), [])
        self.assertIsNone(snd.S["planted_at"])
        self.assertEqual(self.seen(12.81), ["install_dem_a"])
        self.assertEqual((snd.S["planted_at"], snd.S["bomb_pos"]), (12.81, [100.0, 0.0, 0.0]))
        self.assertEqual(self.credited, [PID[ATTACKER]])
        self.assertIn("check_demolition_dem_a", names(self.tick(12.81 + snd.BOMB_MS / 1000.0)))

    def test_without_a_start(self):
        self.assertEqual(self.say("check_finish", 10.0), [])
        self.assertEqual(self.seen(12.7), [])
        self.assertEqual(self.seen(12.9), ["install_dem_a"])

    def test_the_real_times_count_at_once(self):
        for took in (3.5, 5.0):                                 # official: 3.51 the shortest
            with self.subTest(took=took):
                self.say("check_start", 10.0)
                self.assertEqual(self.say("check_finish", 10.0 + took), ["install_dem_a"])
                self.assertEqual(self.credited, [])
                snd.start_match(self.players, now=0.0)

    def test_dead_or_gone_before_the_time_is_up(self):
        for gone in (False, True):
            with self.subTest(gone=gone):
                self.say("check_start", 10.0)
                self.say("check_finish", 10.1)
                bots._PLAYERS[ATTACKER]["dead"] = True
                was = list(self.players)
                if gone:
                    self.players = [p for p in was if p.entity != ATTACKER]
                self.assertEqual(self.seen(11.0), ["cancel_install_dem_a_final"])      # free for the next one
                self.assertEqual(self.seen(13.0), [])
                self.assertIsNone(snd.S["planted_at"])
                self.say("check_start", 14.0, 0x404)
                self.assertEqual(self.say("check_finish", 19.0, 0x404), ["install_dem_a"])
                self.players = was
                bots._PLAYERS[ATTACKER]["dead"] = False
                snd.start_match(self.players, now=0.0)

    def test_a_start_said_again_does_not_set_it_back(self):
        for now in (10.0, 11.0, 14.9):
            self.say("check_start", now)
        self.assertEqual(self.say("check_finish", 15.0), ["install_dem_a"])

    def test_let_go_and_again(self):
        self.say("check_start", 10.0)
        self.assertEqual(self.say("check_cancel", 12.0), ["cancel_install_dem_a_final"])
        self.say("check_start", 14.0)
        self.assertEqual(self.say("check_finish", 14.5), [])
        self.assertEqual(self.seen(16.7), [])
        self.assertEqual(self.seen(16.9), ["install_dem_a"])

    def test_nothing_of_it_in_the_next_round(self):
        self.say("check_start", 10.0)
        self.say("check_finish", 10.1)
        snd._end_round(1, snd.REASON_TIMEOUT, 11.0)
        self.assertIsNone(snd.S["early_plant"])
        self.assertEqual(self.seen(13.0), [])

    def test_off(self):
        self.least = 0
        self.assertEqual(self.say("check_finish", 10.0), ["install_dem_a"])


class WhoMaySay(Case):
    """Dec 24: a bomb message counts from the player it names, on the right side, alive, with the bomb (a plant)
    and at the place a moment ago (snd.trigger_refused, login_flow.snd_trigger)."""
    SITE = (1000.0, 100.0, 1000.0)
    MATE = 0x404

    def setUp(self):
        super().setUp()
        self.settings, self.said, self.logged = {}, [], []
        real = snd._setting
        self.match = {e: SimpleNamespace(launch_id=bytes([e & 0xFF]), account_id=PID[e], entity=e, team=t, session=None)
                      for e, t in ((DEFENDER, 1), (ATTACKER, 0), (self.MATE, 1))}
        for obj, name, fn in ((snd, "_setting", lambda k, d: self.settings.get(k, real(k, d))),
                              (snd, "_sites", lambda: {"a": list(self.SITE)}),
                              (snd, "map_data", lambda: {"sites": {"a": list(self.SITE)}}),
                              (login_flow, "_broadcast", self.said.extend),
                              (login_flow, "_bomb_progress", lambda session, payload: None),
                              (login_flow, "_log_event", lambda ev, **kw: ev == "snd" or self.logged.append((ev, kw.get("why")))),
                              (login_flow, "_mission_act", lambda *a: False),
                              (login_flow, "_mapscript_act", lambda *a: False),
                              (login_flow.matchstate, "MATCH", login_flow.matchstate.Match(
                                  players={p.launch_id: p for p in self.match.values()}))):
            p = mock.patch.object(obj, name, fn)
            p.start()
            self.addCleanup(p.stop)
        login_flow._SND_REFUSED_AT.clear()
        self.add(self.MATE, 1)
        self.players.append(P(self.MATE))
        snd.S["carrier"] = ATTACKER
        for e in self.match:
            self.at(e)

    def at(self, ent, far=0.0, ago=0.0):
        bots._PLAYERS[ent].update(pos=[self.SITE[0] + far, self.SITE[1], self.SITE[2]], t=time.monotonic() - ago)

    def why(self, name, ent, pid=None, now=None):
        me = self.match[ent]
        body = snd.PLANT_FINISH_BODIES["a"][4:] if "install" in name else None
        return snd.trigger_refused(me, me.team, trig(name, PID[ent] if pid is None else pid, body), now)

    def send(self, name, ent, pid=None):
        """As it comes in from this player's game."""
        self.said.clear()
        body = snd.PLANT_FINISH_BODIES["a"][4:] if "install" in name else None
        login_flow.snd_trigger(self.match[ent], trig(name, PID[ent] if pid is None else pid, body))
        return [n for n in names(self.said) if "install_dem" in n or "defuse" in n]

    def planted(self):
        snd.S["plant_starts"] = None
        self.plant(now=time.monotonic())
        self.assertIsNotNone(snd.S["planted_at"])

    def test_the_honest_ones(self):
        for name in ("check_start_install_dem_a", "check_cancel_install_dem_a", "check_finish_install_dem_a"):
            self.assertEqual(self.why(name, ATTACKER), "")
        self.assertEqual(self.send("check_start_install_dem_a", ATTACKER), ["start_install_dem_a"])
        self.planted()
        for name in ("check_start_defuse_bomb_a", "check_cancel_defuse_bomb_a", "leave_defuse_bomb_a", "check_defuse_bomb_a"):
            self.assertEqual(self.why(name, DEFENDER), "")
        self.assertEqual(self.send("check_start_defuse_bomb_a", DEFENDER), ["start_defuse_bomb_a"])
        self.assertEqual(self.logged, [])

    def test_in_somebody_elses_name(self):
        self.planted()
        self.send("check_start_defuse_bomb_a", DEFENDER)
        began = dict(snd.S["defuse_starts"])
        for name in ("check_start_defuse_bomb_a", "check_cancel_defuse_bomb_a", "leave_defuse_bomb_a", "check_defuse_bomb_a"):
            for who in (ATTACKER, self.MATE):
                self.assertEqual(self.why(name, who, PID[DEFENDER]), "somebody else's number")
                self.assertEqual(self.send(name, who, PID[DEFENDER]), [])
        self.assertEqual(snd.S["defuse_starts"], began)
        self.assertEqual(snd.S["phase"], "live")
        self.assertEqual(self.logged, [("snd_trigger_refused", "somebody else's number")] * 2)     # (once in 5 s each)

    def test_the_wrong_side(self):
        self.assertEqual(self.why("check_finish_install_dem_a", DEFENDER), "wrong side")
        self.planted()
        self.assertEqual(self.why("check_start_defuse_bomb_a", ATTACKER), "wrong side")
        self.assertEqual(self.send("check_defuse_bomb_a", ATTACKER), [])
        self.assertEqual(snd.S["score"], {0: 0, 1: 0})
        self.match[self.MATE].team = bots.SPECTATOR_TEAM
        self.assertEqual(self.why("check_defuse_bomb_a", self.MATE), "wrong side")

    def test_a_plant_needs_the_bomb_and_a_site(self):
        for c in (None, self.MATE):
            snd.S["carrier"] = c
            self.assertEqual(self.why("check_finish_install_dem_a", ATTACKER), "hasn't the bomb")
        snd.S["carrier"] = ATTACKER
        self.assertEqual(self.why("check_finish_install_dem_x", ATTACKER), "no such site")

    def test_dead(self):
        self.planted()
        self.send("check_start_defuse_bomb_a", DEFENDER)
        bots._PLAYERS[DEFENDER]["dead"] = True
        self.assertEqual(self.why("check_defuse_bomb_a", DEFENDER), "dead")
        self.assertEqual(self.send("check_cancel_defuse_bomb_a", DEFENDER), ["cancel_defuse_bomb_a"])   # letting go counts

    def test_a_cancel_leaves_somebody_elses_defuse_alone(self):
        self.planted()
        self.assertEqual(self.send("check_cancel_defuse_bomb_a", self.MATE), ["cancel_defuse_bomb_a"])
        self.send("check_start_defuse_bomb_a", DEFENDER)
        for who in (ATTACKER, self.MATE):
            self.assertEqual(self.send("check_cancel_defuse_bomb_a", who), [])
        self.assertEqual(snd.S["human_defuse"][0], struct.pack("<I", PID[DEFENDER]))

    def test_far_away(self):
        self.at(ATTACKER, far=5000)
        self.assertEqual(self.why("check_start_install_dem_a", ATTACKER), "too far away")
        self.at(ATTACKER, far=990)
        self.assertEqual(self.why("check_start_install_dem_a", ATTACKER), "")
        self.planted()
        self.at(DEFENDER, far=5000)
        self.assertEqual(self.send("check_defuse_bomb_a", DEFENDER), [])
        self.assertEqual(snd.S["score"], {0: 0, 1: 0})

    def test_a_message_that_comes_late(self):
        self.planted()
        now = time.monotonic()
        snd._note_near(self.players, now)
        self.at(DEFENDER, far=5000)                                 # was there a moment ago, ran on since
        self.assertEqual(self.why("check_defuse_bomb_a", DEFENDER, now=now + 0.1), "")
        bots._PLAYERS[DEFENDER]["t"] = now + 11.0
        self.assertEqual(self.why("check_defuse_bomb_a", DEFENDER, now=now + 11.0), "too far away")

    def test_a_position_that_is_old_or_unknown(self):
        self.planted()
        self.at(DEFENDER, far=3000, ago=4.0)
        self.assertEqual(self.why("check_defuse_bomb_a", DEFENDER), "")
        for q in ({"pos": None}, {"t": None}):
            self.at(DEFENDER, far=9000)
            bots._PLAYERS[DEFENDER].update(q)
            self.assertEqual(self.why("check_defuse_bomb_a", DEFENDER), "")
        self.at(DEFENDER, far=9000)
        snd.S["bomb_pos"] = None
        self.assertEqual(self.why("check_defuse_bomb_a", DEFENDER), "")

    def test_the_planters_position_was_an_old_one(self):
        self.planted()
        snd.S["bomb_pos"] = [9000.0, 100.0, 9000.0]
        self.assertEqual(self.why("check_defuse_bomb_a", DEFENDER), "")         # at the site's spot

    def test_the_tick_notes_who_is_there(self):
        self.tick(time.monotonic())
        self.assertEqual({k for k in snd.S["near"]}, {(e, "a") for e in self.match})

    def test_not_in_the_match(self):
        login_flow.snd_trigger(SimpleNamespace(launch_id=b"nobody"), trig("check_start_install_dem_a", PID[ATTACKER]))
        self.assertEqual((self.said, self.logged), ([], [("snd_trigger_refused", "not in the match")]))

    def test_other_triggers_and_other_modes(self):
        self.assertEqual(self.why("input_f_t_tram1", DEFENDER, PID[ATTACKER]), "")
        snd.reset()                                                 # (Mission Demolition: its own script answers)
        self.assertEqual(self.why("check_finish_install_dem_a", DEFENDER, PID[ATTACKER]), "")
        with (mock.patch.dict(login_flow._MISSION, run=object()),
              mock.patch.object(login_flow, "_mission_act", side_effect=lambda *a: True) as mission):
            login_flow.snd_trigger(self.match[DEFENDER], trig("check_finish_install_dem_a", PID[ATTACKER], bytes(45)))
        self.assertEqual((mission.call_count, self.logged), (1, []))

    def test_off(self):
        self.planted()
        self.settings["snd_trigger_checks"] = False
        self.at(ATTACKER, far=9000)
        self.assertEqual(self.why("check_defuse_bomb_a", ATTACKER, PID[DEFENDER]), "")


class LateBombTriggers(Case):
    def test_leaving_the_bomb_after_the_defuse_plants_nothing(self):
        """The respawn takes the defuser off the bomb's spot: their game sends leave_defuse_bomb_a."""
        self.plant()
        self.defuse()
        body = snd.PLANT_FINISH_BODIES["a"][4:]
        for now in (20.5, 26.2, 28.0):
            self.tick(now)
            for name in ("leave_defuse_bomb_a", "check_cancel_defuse_bomb_a", "check_start_defuse_bomb_a"):
                self.assertEqual(snd.on_trigger(trig(name, PID[DEFENDER], body), now=now), [], (now, name))
        self.assertIsNone(snd.S.get("planted_body"))
        self.assertIsNone(snd.S.get("human_defuse"))

    def test_giving_up_a_plant_after_it_is_down(self):
        self.plant()
        body = snd.PLANT_FINISH_BODIES["a"][4:]
        self.assertEqual(snd.on_trigger(trig("leave_install_dem_a", PID[ATTACKER], body), now=11.0), [])
        self.assertIsNotNone(snd.S["planted_at"])

    def test_the_usual_cancels_still_answered(self):
        body = snd.PLANT_START_BODIES["a"][4:]
        out = snd.on_trigger(trig("check_cancel_install_dem_a", PID[ATTACKER], body), now=5.0)
        self.assertEqual(names(out), ["cancel_install_dem_a_final"])
        self.plant()
        self.assertEqual(names(snd.on_trigger(trig("check_start_defuse_bomb_a", PID[DEFENDER]), now=12.0)),
                         ["start_defuse_bomb_a"])
        self.assertEqual(names(snd.on_trigger(trig("check_cancel_defuse_bomb_a", PID[DEFENDER]), now=13.0)),
                         ["cancel_defuse_bomb_a"])


class DefuserGone(Case):
    def start(self):
        self.plant()
        snd.on_trigger(trig("check_start_defuse_bomb_a", PID[DEFENDER]), now=12.0)
        self.assertIsNotNone(snd.S["human_defuse"])
        self.add(SPECTATOR, 1)                          # a second defender, so the round goes on
        self.players.append(P(SPECTATOR))

    def test_dies_defusing(self):
        self.start()
        bots._PLAYERS[DEFENDER]["dead"] = True
        self.assertEqual(names(self.tick(13.0)), [])       # their own game's cancel first
        self.assertEqual(names(self.tick(14.1)), ["cancel_defuse_bomb_a"])
        self.assertIsNone(snd.S["human_defuse"])
        self.assertEqual(names(self.tick(14.2)), [])
        self.assertEqual(names(self.defuse(now=15.0)), ["defuse_bomb_a"])
        self.next_round_goes(15.0)

    def test_leaves_defusing(self):
        self.start()
        self.players.pop(0)
        self.assertEqual(names(self.tick(13.0)), ["cancel_defuse_bomb_a"])
        self.assertNotIn("cancel_defuse_bomb_a", names(self.tick(30.0)))
        self.assertEqual(snd.S["phase"], "live")


class OneFailureCostsOneStep(Case):
    def test_a_player_who_cannot_be_brought_back(self):
        self.plant()
        self.defuse()

        def back(ent, pos=None):
            if ent == DEFENDER:
                raise KeyError("block")
            self.revived.append(ent)
            return [b"\x8d"]
        out = self.tick(26.1, back)
        self.assertEqual(out[0], b"\x3b\x0b")
        self.assertEqual(self.revived, [ATTACKER])
        self.assertEqual(self.tick(27.7)[0], b"\x3b\x0a")

    def test_the_round_clock_runs_though_the_bots_part_fails(self):
        with mock.patch.object(snd, "_bot_defuse", side_effect=ValueError("x")), \
                mock.patch.object(snd, "_roles", side_effect=ValueError("y")):
            self.plant(now=10.0)
            self.tick(20.0)
            self.assertIn("check_demolition_dem_a", names(self.tick(50.1)))
        self.assertEqual(snd.S["phase"], "ended")

    def test_it_is_in_the_event_log(self):
        seen = []
        with mock.patch.object(snd, "ERROR_HOOK", lambda where, exc: seen.append(where)), \
                mock.patch.object(snd, "_roles", side_effect=ValueError("y")):
            self.tick(1.0)
            self.tick(1.1)
        self.assertEqual(seen, ["snd roles"])          # once per 10 s


if __name__ == "__main__":
    unittest.main()
