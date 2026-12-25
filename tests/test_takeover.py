# SPDX-License-Identifier: AGPL-3.0-only
"""Resource Takeover (mode 23, takeover.py): the game's wave table, the NPCs,
the trinitium they drop and the score."""

from pathlib import Path
import struct
import sys
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sightline_dev.testpaths import REPLAY_17 as _REPLAY_17  # noqa: E402

from ironsight_retail.protocol import Frame  # noqa: E402
from sightline_dev import takeover as tk  # noqa: E402
from sightline_dev import login_flow, matchstate  # noqa: E402

REPLAY = Path(_REPLAY_17)


@unittest.skipUnless(tk.DATA, "no takeover_data.json")
class Data(unittest.TestCase):
    def test_the_wave_table(self):
        gs = tk.groups()
        self.assertEqual(len(gs), 48)
        self.assertEqual([g["zone"] for g in gs[:4]], ["a", "b", "c", "e"])
        first = tk.spawns(gs[0])
        self.assertEqual([n["prop"] for n in first],
                         ["npc_takeover_sentinel", "npc_takeover_sentinel", "npc_takeover_heavy"])
        self.assertEqual([n["hp"] for n in first], [400.0, 400.0, 600.0])
        self.assertEqual([n["drop"] for n in first], [1, 1, 2])
        reaper = [n for n in tk.spawns(gs[3]) if n["reaper"]]
        self.assertEqual(len(reaper), 1)
        self.assertEqual((reaper[0]["hp"], reaper[0]["drop"], reaper[0]["gun"]), (3000.0, 6, 9101))
        self.assertFalse(any(n["prop"] == "npc_takeover_bomber" for n in tk.spawns(gs[3])))   # left out

    def test_every_map_of_the_mode_has_its_four_zones(self):
        maps = tk.DATA["maps"]
        self.assertGreaterEqual(len(maps), 13)
        for mid, m in maps.items():
            self.assertEqual(sorted(m["zones"]), ["a", "b", "c", "e"], mid)
        st = tk.zone(1024, "a")
        self.assertEqual([round(v) for v in st["pos"]], [-2634, 527, 147])     # Station


@unittest.skipUnless(tk.DATA, "no takeover_data.json")
class Rules(unittest.TestCase):
    def setUp(self):
        tk.reset(True, 1024)
        self.addCleanup(tk.reset)

    def test_the_first_group_15_s_in_the_next_15_s_after_the_last_one_falls(self):
        self.assertIsNone(tk.due(100.0, None))
        self.assertIsNone(tk.due(114.0, 100.0))
        g = tk.due(115.0, 100.0)
        self.assertEqual(g["group"], 1)
        tk.spawned(11, {"drop": 1})
        tk.spawned(12, {"drop": 2})
        self.assertIsNone(tk.due(200.0, 100.0))                     # still up
        self.assertEqual(tk.died(11, 201.0)["drop"], 1)
        self.assertIsNone(tk.due(230.0, 100.0))
        tk.died(12, 202.0)
        self.assertIsNone(tk.due(216.0, 100.0))
        self.assertEqual(tk.due(217.0, 100.0)["group"], 2)

    def test_trinitium_scores_for_the_toucher_and_80_wins(self):
        tk.S["win"] = 3
        for obj in (1, 2, 3, 4):
            tk.drop(obj, (0, 0, 0), 10.0)
        self.assertTrue(tk.picked(1, 0))
        self.assertFalse(tk.picked(1, 1))                           # taken already
        self.assertTrue(tk.picked(2, 1))
        self.assertTrue(tk.picked(3, 1))
        self.assertEqual(tk.scores(), {0: 1, 1: 2})
        self.assertFalse(tk.decided())
        tk.drop(5, (0, 0, 0), 10.0)
        self.assertTrue(tk.picked(5, 1))
        self.assertTrue(tk.decided())
        self.assertEqual(tk.S["winner"], 1)
        self.assertEqual(tk.expired(39.9), [])
        self.assertEqual(tk.expired(40.0), [4])                     # 30 s untouched

    def test_the_12th_metal_reaper_ends_it_on_the_score(self):
        tk.S["score"] = {0: 7, 1: 5}
        for i in range(12):
            tk.spawned(100 + i, {"reaper": True, "drop": 6})
            tk.died(100 + i, 50.0 + i)
        self.assertTrue(tk.decided())
        self.assertEqual(tk.S["winner"], 0)


class Hud(unittest.TestCase):
    def setUp(self):
        tk.reset(True, 1024)
        self.addCleanup(tk.reset)

    def test_the_keys_are_the_objects_names(self):
        self.assertEqual(tk.name_key("target_a").hex(), "000090136144c084")      # Front Line's, known
        self.assertEqual(tk.HUD_KEYS["a"].hex(), "004928c0440ed4a1")

    def test_counts_up_and_down_never_below_zero(self):
        tk.npc_in("c")
        tk.npc_in("c")
        tk.npc_out("c")
        self.assertEqual(tk.S["hud"]["c"], 1)
        tk.npc_out("c")
        tk.npc_out("c")
        self.assertEqual(tk.S["hud"]["c"], 0)


class FakeSession:
    def __init__(self, launch_id, account_id):
        self.launch_id, self.account_id = launch_id, account_id
        self.pushed = []
        self.push = self.pushed.append


@unittest.skipUnless(REPLAY.exists() and tk.DATA, "needs the recorded replay")
class InTheMatch(unittest.TestCase):
    def setUp(self):
        login_flow.REPLAY_PATH = str(REPLAY)
        settings = login_flow.match_settings
        self.addCleanup(setattr, login_flow, "match_settings", settings)
        login_flow.match_settings = lambda: dict(settings(), takeover_waves=True, raw_modes=True)
        current = login_flow.current_map
        self.addCleanup(setattr, login_flow, "current_map", current)
        login_flow.current_map = lambda: 1024                      # Station
        matchstate.MATCH.players.clear()
        self.addCleanup(matchstate.MATCH.players.clear)
        self.addCleanup(tk.reset)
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
        self.a = FakeSession(b"T" * 16, 31)
        login_flow._match_mode[self.a.launch_id] = tk.MODE
        self.addCleanup(login_flow._match_mode.pop, self.a.launch_id, None)
        self.out = list(self.handler(self.a, Frame(0, bytes.fromhex("770000000000000000370000000000"))))
        self.pa = matchstate.MATCH.by_launch(self.a.launch_id)
        login_flow._round_clock[self.a.launch_id] = time.monotonic()

    def sent(self):
        return [m for msgs in self.a.pushed for m in (msgs if isinstance(msgs, list) else [msgs])
                if isinstance(m, (bytes, bytearray))]

    def test_the_sentinels_come_drop_trinitium_and_it_scores(self):
        self.assertTrue(tk.active())
        login_flow.bots._STATE["live_at"] = time.monotonic() - 16.0
        self.a.pushed.clear()
        login_flow._takeover_tick()
        npcs = dict(tk.S["alive"])
        self.assertEqual(len(npcs), 3)
        afs = [m for m in self.sent() if m[:1] == b"\xaf"]
        self.assertEqual(len(afs), 3)
        self.assertTrue(all(b"npc_takeover_" in m and b"takeover_" in m for m in afs))
        bots = login_flow.bots._STATE["bots"]
        for ent in npcs:
            self.assertEqual(bots[ent]["team"], tk.NPC_TEAM)
            z = tk.zone(1024, "a")
            self.assertLessEqual(abs(bots[ent]["pos"][0] - z["pos"][0]), z["half"][0] + 1)
        heavy = next(e for e, n in npcs.items() if n["prop"] == "npc_takeover_heavy")
        self.assertEqual(bots[heavy]["hp"], tk.HP["npc_takeover_heavy"])   # A player's numbers (takeover_hp)
        # the player kills the heavy: two trinitium where it fell
        out = []
        login_flow.bots._kill_bot(heavy, self.pa.entity, 101, time.monotonic(), out, lambda m: None)
        drops = [m for m in out if m[:2] == b"\xb1\x06" and struct.unpack_from("<H", m, 2)[0] == 7007]
        self.assertEqual(len(drops), 2)
        obj = struct.unpack_from("<I", drops[0], 14)[0]
        got = login_flow._takeover_pickup(self.pa.entity, b"\xb3" + struct.pack("<I", obj), self.pa)
        self.assertEqual(got[0], b"\xb4" + struct.pack("<II", self.pa.entity, obj))
        team = login_flow.player_team(self.pa)
        self.assertEqual(tk.scores()[team], 1)
        self.assertEqual(struct.unpack_from("<II", got[1], 5)[team], 1)
        self.assertEqual(login_flow._team_scores(tk.MODE)[team], 1)
        self.assertFalse(login_flow._score_reached(tk.MODE))
        # it doesn't come back
        self.assertFalse(login_flow.bots._STATE["bots"][heavy].get("dead_until"))
        self.assertNotIn(heavy, tk.S["alive"])

    def _coin(self, pos):
        obj = login_flow.bots.next_id()
        tk.drop(obj, pos, time.monotonic(), 2)
        return obj

    def test_a_joiner_gets_the_coins_on_the_ground(self):
        self.assertEqual(login_flow._takeover_lying(), [])
        obj = self._coin([100.0, 20.0, 300.0])
        got = login_flow._takeover_lying()
        self.assertEqual(len(got), 1)
        self.assertEqual(got[0][:2], b"\xb1\x06")
        self.assertEqual(struct.unpack_from("<I", got[0], 14)[0], obj)
        self.assertEqual(struct.unpack_from("<3h", got[0], 18), (100, 20, 300))
        self.assertIn(got[0], login_flow._takeover_lying())
        tk.S["drops"].clear()
        self.assertEqual(login_flow._takeover_lying(), [])

    def test_a_coin_the_players_game_never_asks_for(self):
        lf, ent = login_flow, self.pa.entity
        settings = lf.match_settings
        events = []
        log = lf._log_event
        self.addCleanup(setattr, lf, "_log_event", log)
        lf._log_event = lambda kind, **kw: events.append((kind, kw))
        team = lf.player_team(self.pa)
        lf.bots._PLAYERS.setdefault(ent, {}).update(pos=[0.0, 0.0, 0.0], dead=False, team=team)
        obj, far = self._coin([60.0, 10.0, 0.0]), self._coin([300.0, 10.0, 0.0])
        now = time.monotonic()
        self.assertEqual(lf._takeover_players_collect(now), [])
        self.assertEqual(lf._takeover_players_collect(now + 0.3), [])
        self.assertEqual(events, [])                                        # their game has its time to ask
        self.assertEqual(lf._takeover_players_collect(now + 0.6), [])        # off: noted once, nothing given
        lf._takeover_players_collect(now + 0.8)
        self.assertEqual([(k, kw["cm"], kw["given"]) for k, kw in events], [("takeover_coin_no_touch", 60, False)])
        self.assertIn(obj, tk.S["drops"])
        lf.match_settings = lambda: dict(settings(), takeover_server_pickup=True)
        got = lf._takeover_players_collect(now + 1.0)
        self.assertEqual(got[0], b"\xb4" + struct.pack("<II", ent, obj))
        self.assertEqual(tk.scores()[team], 2)
        self.assertEqual(list(tk.S["drops"]), [far])
        lf.bots._PLAYERS[ent].update(pos=[300.0, 0.0, 0.0], dead=True)       # a dead player takes nothing
        lf._takeover_players_collect(now + 2.0)
        self.assertEqual(lf._takeover_players_collect(now + 3.0), [])

    def test_coin_values_trial(self):
        """Nov 21, a player: one coin a unit, worth its points (heavy 2), and with coin sizes the medium one"""
        settings = login_flow.match_settings
        login_flow.match_settings = lambda: dict(settings(), takeover_coin_values=True, takeover_coin_sizes=True)
        login_flow.bots._STATE["live_at"] = time.monotonic() - 16.0
        login_flow._takeover_tick()
        npcs = dict(tk.S["alive"])
        heavy = next(e for e, n in npcs.items() if n["prop"] == "npc_takeover_heavy")
        out = []
        login_flow.bots._kill_bot(heavy, self.pa.entity, 101, time.monotonic(), out, lambda m: None)
        drops = [m for m in out if m[:2] == b"\xb1\x06"]
        self.assertEqual(len(drops), 1)
        self.assertEqual(struct.unpack_from("<H", drops[0], 2)[0], 7008)          # trinitum_medium
        obj = struct.unpack_from("<I", drops[0], 14)[0]
        got = login_flow._takeover_pickup(self.pa.entity, b"\xb3" + struct.pack("<I", obj), self.pa)
        team = login_flow.player_team(self.pa)
        self.assertEqual(tk.scores()[team], 2)
        self.assertEqual(struct.unpack_from("<I", got[1], 21)[0], 2)             # the player's +0xCC0 points
        sentinel = next(e for e, n in npcs.items() if n["prop"] == "npc_takeover_sentinel")
        out = []
        login_flow.bots._kill_bot(sentinel, self.pa.entity, 101, time.monotonic(), out, lambda m: None)
        drops = [m for m in out if m[:2] == b"\xb1\x06"]
        self.assertEqual([struct.unpack_from("<H", m, 2)[0] for m in drops], [7007])
        obj = struct.unpack_from("<I", drops[0], 14)[0]
        login_flow._takeover_pickup(self.pa.entity, b"\xb3" + struct.pack("<I", obj), self.pa)
        self.assertEqual(tk.scores()[team], 3)

    def test_full_bar_trial(self):
        """Nov 21, a player: a Takeover unit's bar starts full: its health goes out in the game's own scale (the wave
        table's 400 for a sentinel), and its toughness is ours"""
        settings = login_flow.match_settings
        login_flow.match_settings = lambda: dict(settings(), takeover_full_bar=True, takeover_hp_rate=0.85)
        login_flow.bots._STATE["live_at"] = time.monotonic() - 16.0
        self.a.pushed.clear()
        login_flow._takeover_tick()
        bots = login_flow.bots._STATE["bots"]
        ent, npc = next((e, n) for e, n in tk.S["alive"].items() if n["prop"] == "npc_takeover_sentinel")
        self.assertEqual(npc["game_hp"], 400.0)
        self.assertAlmostEqual(bots[ent]["hp"], tk.HP["npc_takeover_sentinel"] * 0.85)
        af = [m for m in self.sent() if m[:1] == b"\xaf" and struct.pack("<I", ent) in m]
        tail = login_flow.bots.tail_len
        b = af[-1]
        got = [struct.unpack_from("<f", b, k)[0] for k in range(len(b) - 4)]
        self.assertTrue(any(abs(v - 400.0) < 0.01 for v in got))                 # the bar's start: full
        msg = login_flow.bots.change_hp(ent, bots[ent]["hp"] / 2)
        self.assertAlmostEqual(struct.unpack_from("<f", msg, 6)[0], 200.0, places=2)

    def test_drop_bot_and_quiet_bomber_trials(self):
        """Nov 21, a player: a Drop Bot (10044, no gun, walks about, never fights) comes with a group; a Bomber's own
        blast death leaves no kill feed line (the NPC leaves at once)"""
        settings = login_flow.match_settings
        login_flow.match_settings = lambda: dict(settings(), takeover_dropbots=1.0, takeover_coin_values=True)
        login_flow.bots._STATE["live_at"] = time.monotonic() - 16.0
        login_flow._takeover_tick()
        bots = login_flow.bots._STATE["bots"]
        drop = [e for e, n in tk.S["alive"].items() if n["prop"] == tk.DROPBOT]
        self.assertEqual(len(drop), 1)
        b = bots[drop[0]]
        self.assertTrue(b["pacifist"])
        d, _end = login_flow.parse_loadout_block(b["af"], b["ent_at"] + 4)
        self.assertEqual(d["char"][0], 10044)
        self.assertEqual([d["weapons"][k] for k in (0, 1, 4)], [None, None, None])
        # killed: one coin worth 4
        out = []
        login_flow.bots._kill_bot(drop[0], self.pa.entity, 101, time.monotonic(), out, lambda m: None)
        coins = [m for m in out if m[:2] == b"\xb1\x06"]
        self.assertEqual(len(coins), 1)
        self.assertEqual(tk.S["drops"][struct.unpack_from("<I", coins[0], 14)[0]]["value"], 4)
        # a quiet death: no KillPlayer, RemovePlayer at once
        other = next(e for e in tk.S["alive"] if e != drop[0])
        out = []
        login_flow.bots._kill_bot(other, other, 203, time.monotonic(), out, lambda m: None, quiet=True)
        self.assertFalse([m for m in out if m[:1] == b"\xae"])
        self.assertTrue([m for m in out if m[:1] == b"\xb0"])
        self.assertNotIn(other, bots)

    def test_a_body_stays_while_its_trinitium_can_lie_there(self):
        """Nov 14, a player's report. The drop names the
        NPC as its victim; the NPC left the match 5 s after it fell."""
        self.assertEqual(login_flow.bots._STATE["npc_body_seconds"], tk.TRINITIUM_S + 1.0)
        login_flow.bots._STATE["live_at"] = time.monotonic() - 16.0
        login_flow._takeover_tick()
        ent = next(iter(tk.S["alive"]))
        now = time.monotonic()
        with login_flow.bots._STATE["lock"]:
            before = len(login_flow.bots._STATE["timers"])
        login_flow.bots._kill_bot(ent, self.pa.entity, 101, now, [], lambda m: None)
        with login_flow.bots._STATE["lock"]:
            new = login_flow.bots._STATE["timers"][before:]
        self.assertTrue(any(abs(due - (now + tk.TRINITIUM_S + 1.0)) < 0.01 for due, _fn in new))
        self.assertFalse(any(abs(due - (now + login_flow.bots.NPC_BODY_SECONDS)) < 0.01 for due, _fn in new))

    def test_the_npcs_wear_their_own_character_and_carry_their_guns(self):
        # Nov 12, a player's report
        login_flow.bots._STATE["live_at"] = time.monotonic() - 16.0
        self.a.pushed.clear()
        login_flow._takeover_tick()
        npcs = dict(tk.S["alive"])
        bots = login_flow.bots._STATE["bots"]
        afs = {struct.unpack_from("<I", m, 1)[0]: m for m in self.sent() if m[:1] == b"\xaf"}
        for ent, npc in npcs.items():
            b = bots[ent]
            d, _end = login_flow.parse_loadout_block(b["af"], b["ent_at"] + 4)
            self.assertEqual(d["char"], (npc["char"], 0xFFFF, 0))
            self.assertTrue(all(g is None for g in d["gear"]))
            self.assertEqual(d["weapons"][0][0], (npc["gun"], npc.get("skin", 0xFFFF), 0))
            self.assertEqual(d["weapons"][1][0][0], tk.DATA["props"][npc["prop"]]["secondary"])
            # Nov 14, a player: sentinels and heavies knife an enemy up close
            # (never the Metal Reaper): Varient White Karambit for sentinels,
            # Varient Black for heavies
            want = (197, 30667) if npc["prop"].startswith("npc_takeover_heavy") else (197, 30668)
            self.assertEqual(d["weapons"][4][0], (want[0], want[1], 0))
            self.assertEqual(login_flow._bot_melee_gun(ent), 197)
            self.assertEqual(d["tail"][login_flow.gungame.ROLE_AT + 1 + d["tail"][login_flow.gungame.ROLE_AT]], 0)
            char = struct.pack("<HHQ", npc["char"], 0xFFFF, 0)
            self.assertTrue(any(char in m and npc["prop"].encode() in m for m in afs.values()))   # as sent
            pos = list(b["pos"])
            self.assertTrue(login_flow.bots._knife_swing(ent, b, "player", self.pa.entity,
                                                         [pos[0] + 50, pos[1], pos[2]], time.monotonic(), []))
            b.pop("melee_on", None)

    def test_suicide_bomber_trial(self):
        settings = login_flow.match_settings
        login_flow.match_settings = lambda: dict(settings(), takeover_bombers=True)
        group = next(g for g in tk.DATA["groups"] if any(s["prop"] == tk.BOMBER for s in g["spawns"]))
        due = tk.due
        self.addCleanup(setattr, tk, "due", due)
        tk.due = lambda now, live_at: group
        login_flow.bots._STATE["live_at"] = time.monotonic() - 16.0
        login_flow._takeover_tick()
        tk.due = due
        bots = login_flow.bots._STATE["bots"]
        bomb = [e for e, n in tk.S["alive"].items() if n["prop"] == tk.BOMBER]
        self.assertTrue(bomb)
        ent = bomb[0]
        b = bots[ent]
        self.assertTrue(b.get("bomber"))
        d, _end = login_flow.parse_loadout_block(b["af"], b["ent_at"] + 4)
        self.assertEqual(d["weapons"][0][0][0], 203)            # gun_info 203 "bomber"
        self.assertIsNone(d["weapons"][4])                      # no knife
        others = [e for e, o in bots.items() if o.get("team") in (0, 1) and o["hp"] > 0 and o.get("pos")]
        if not others:
            self.skipTest("no player-side bot in this match")
        target = others[0]
        tb = bots[target]
        tb["pos"] = [b["pos"][0] + 150.0, b["pos"][1], b["pos"][2]]
        tb.pop("protected_until", None)
        before = tb["hp"]
        tcp, shots = [], []
        with login_flow.bots._STATE["lock"]:
            # farther than BOMBER_BLAST_AT: it runs in, no shot
            login_flow.bots._bomber_go(ent, b, "bot", target, [b["pos"][0] + 900.0, b["pos"][1], b["pos"][2]],
                                       time.monotonic(), tcp, shots, lambda m: None)
            self.assertEqual(shots, [])
            self.assertTrue(b.get("push"))
            # just came in: not armed yet (bots.BOMBER_ARM_S after its AddPlayer went out)
            self.assertNotIn("unannounced", b)
            self.assertGreater(b.get("armed_at", 0.0), time.monotonic())
            login_flow.bots._bomber_go(ent, b, "bot", target, list(tb["pos"]), time.monotonic(), tcp, shots,
                                       lambda m: None)
            self.assertFalse(any(m[:1] == b"\x9b" for m in tcp))
            b["armed_at"] = 0.0                                          # a second later
            login_flow.bots._bomber_go(ent, b, "bot", target, list(tb["pos"]), time.monotonic(), tcp, shots,
                                       lambda m: None)
        throw = [m for m in tcp if m[:1] == b"\x9b"]
        self.assertEqual(len(throw), 1)                                  # its charge, as a grenade
        self.assertEqual(struct.unpack_from("<H", throw[0], 1)[0], 203)
        self.assertEqual(struct.unpack_from("<I", throw[0], 3 + 4 + 52 + 1 + 4)[0], ent)   # the bomber threw it
        self.assertTrue(any(m[:1] == b"\x8f" for m in tcp))             # and it goes off
        self.assertLess(tb["hp"], before)
        self.assertEqual(b["hp"], 0)
        self.assertNotIn(ent, tk.S["alive"])
        self.assertFalse(any(m[:2] == b"\xb1\x06" for m in tcp))       # went off: no trinitium

    def test_bomber_shot_down_drops_an_emp_grenade(self):
        settings = login_flow.match_settings
        login_flow.match_settings = lambda: dict(settings(), takeover_bombers=True)
        group = next(g for g in tk.DATA["groups"] if any(s["prop"] == tk.BOMBER for s in g["spawns"]))
        due = tk.due
        self.addCleanup(setattr, tk, "due", due)
        tk.due = lambda now, live_at: group
        login_flow.bots._STATE["live_at"] = time.monotonic() - 16.0
        login_flow._takeover_tick()
        tk.due = due
        ent = next(e for e, n in tk.S["alive"].items() if n["prop"] == tk.BOMBER)
        out = []
        login_flow.bots._STATE["bots"][ent]["hp"] = 0
        login_flow.bots._kill_bot(ent, self.pa.entity, 101, time.monotonic(), out, lambda m: None)
        items = [struct.unpack_from("<H", m, 2)[0] for m in out if m[:2] == b"\xb1\x06"]
        self.assertIn(5012, items)                                         # EMP Grenade
        self.assertIn(tk.ITEM, items)                                      # and its trinitium

    def test_bots_collect_trinitium(self):
        # Nov 15, a player's report
        login_flow.bots._STATE["live_at"] = time.monotonic() - 16.0
        login_flow._takeover_tick()
        bots = login_flow.bots._STATE["bots"]
        side = [e for e, b in bots.items() if b.get("team") in (0, 1) and not b.get("npc") and b["hp"] > 0
                and b.get("pos")]
        if not side:
            self.skipTest("no player-side bot in this match")
        ent = side[0]
        b = bots[ent]
        team = b["team"]
        far, near = 0x7F0001, 0x7F0002
        now = time.monotonic()
        tk.drop(far, [b["pos"][0] + 1500.0, b["pos"][1], b["pos"][2]], now)
        before = tk.scores().get(team, 0)
        self.assertEqual(login_flow._takeover_bots_collect(), [])
        self.assertEqual(b.get("focus_trinitium"), far)                 # on its way
        self.assertEqual(b.get("focus"), [b["pos"][0] + 1500.0, b["pos"][1], b["pos"][2]])
        tk.drop(near, [b["pos"][0] + 50.0, b["pos"][1], b["pos"][2]], now)
        out = login_flow._takeover_bots_collect()
        self.assertIn(b"\xb4" + struct.pack("<II", ent, near), out)       # taken
        self.assertEqual(tk.scores().get(team, 0), before + 1)
        self.assertNotIn(near, tk.S["drops"])
        tk.S["drops"].pop(far, None)
        login_flow._takeover_bots_collect()
        self.assertNotIn("focus", b)                                       # nothing left: back to roaming

    def test_health_table(self):
        gs = tk.groups()
        first = tk.spawns(gs[0], hp=tk.HP)
        self.assertEqual([n["hp"] for n in first], [300.0, 300.0, 500.0])
        reaper = [n for n in tk.spawns(gs[3], hp=tk.HP) if n["reaper"]]
        self.assertEqual(reaper[0]["hp"], 3000.0)                          # the Reaper keeps its own
        group = next(g for g in tk.DATA["groups"] if any(s["prop"] == tk.BOMBER for s in g["spawns"]))
        bombers = [n for n in tk.spawns(group, bombers=True, hp=tk.HP) if n["bomber"]]
        self.assertTrue(bombers and all(n["hp"] == 150.0 for n in bombers))
        colours = {s["prop"] for g in tk.DATA["groups"] for s in g["spawns"]} - {tk.REAPER}
        self.assertEqual(colours - set(tk.HP), set())                      # every kind in the waves has a number

    def test_no_bombers_unless_set(self):
        group = next(g for g in tk.DATA["groups"] if any(s["prop"] == tk.BOMBER for s in g["spawns"]))
        self.assertFalse(any(n["bomber"] for n in tk.spawns(group)))
        self.assertTrue(any(n["bomber"] for n in tk.spawns(group, bombers=True)))

    def test_no_knife_with_takeover_npc_melee_off(self):
        settings = login_flow.match_settings
        login_flow.match_settings = lambda: dict(settings(), takeover_npc_melee=False)
        login_flow.bots._STATE["npc_knife"] = False
        login_flow.bots._STATE["live_at"] = time.monotonic() - 16.0
        login_flow._takeover_tick()
        bots = login_flow.bots._STATE["bots"]
        for ent in tk.S["alive"]:
            b = bots[ent]
            d, _end = login_flow.parse_loadout_block(b["af"], b["ent_at"] + 4)
            self.assertIsNone(d["weapons"][4])
            pos = list(b["pos"])
            self.assertFalse(login_flow.bots._knife_swing(ent, b, "player", self.pa.entity,
                                                          [pos[0] + 50, pos[1], pos[2]], time.monotonic(), []))

    def test_the_npcs_on_every_minimap(self):
        """Nov 14, a player's report"""
        login_flow.bots._STATE["live_at"] = time.monotonic() - 16.0
        login_flow._takeover_tick()
        self.a.pushed.clear()
        tk.S["marks_at"] = 0.0
        login_flow._takeover_tick()
        marks = [m for m in self.sent() if m[:2] == b"\x9a\x00"]
        self.assertEqual(sorted(struct.unpack_from("<III", m, 2)[1] for m in marks), sorted(tk.S["alive"]))
        self.assertTrue(all(struct.unpack_from("<III", m, 2)[0] == self.pa.entity for m in marks))
        self.assertTrue(all(struct.unpack_from("<III", m, 2)[2] == tk.MARK_MS for m in marks))
        self.a.pushed.clear()
        login_flow._takeover_tick()                     # not again within the second
        self.assertFalse([m for m in self.sent() if m[:2] == b"\x9a\x00"])
        settings = login_flow.match_settings
        login_flow.match_settings = lambda: dict(settings(), takeover_npc_marks=False)
        tk.S["marks_at"] = 0.0
        login_flow._takeover_tick()
        self.assertFalse([m for m in self.sent() if m[:2] == b"\x9a\x00"])

    def test_the_metal_reaper_keeps_its_own_map_icon(self):
        """Nov 15, a player: a report
        (the game's blue mech icon; our mark added a red dot)."""
        tk.S["alive"] = {0x7F00AAAA: {"prop": tk.REAPER}, 0x7F00BBBB: {"prop": "npc_takeover_sentinel"}}
        marked = [struct.unpack_from("<III", m, 2)[1] for m in tk.mark_msgs(7)]
        self.assertEqual(marked, [0x7F00BBBB])
        marked = [struct.unpack_from("<III", m, 2)[1] for m in tk.mark_msgs(7, reaper_mark=True)]
        self.assertEqual(marked, [0x7F00AAAA, 0x7F00BBBB])

    def test_emp_bullets_on_npcs(self):
        """Nov 14, a player's report:
        the game's hit table, emp 20 on sentinels, 60 on the NPC drone."""
        login_flow.bots._STATE["live_at"] = time.monotonic() - 16.0
        login_flow._takeover_tick()
        sentinel = next(iter(tk.S["alive"]))
        tk.S["alive"][0x7F00FFFF] = {"prop": tk.REAPER}
        emp = login_flow._emp_ammo_on
        self.addCleanup(setattr, login_flow, "_emp_ammo_on", emp)
        login_flow._emp_ammo_on = lambda aid, gun: True
        self.assertAlmostEqual(login_flow._npc_hit_bonus(sentinel, self.pa.entity, 5, 30.0), 3.0)      # +10%
        self.assertAlmostEqual(login_flow._npc_hit_bonus(0x7F00FFFF, self.pa.entity, 5, 30.0), 9.0)    # +30%
        self.assertEqual(login_flow._npc_hit_bonus(sentinel, self.pa.entity, 240, 50.0), 0.0)          # a knife
        login_flow._emp_ammo_on = lambda aid, gun: False
        self.assertEqual(login_flow._npc_hit_bonus(sentinel, self.pa.entity, 5, 30.0), 0.0)

    def test_npc_level_zero_trial(self):
        """Nov 13, a player;
        Nov 15: every kind, by default (no setting needed)."""
        login_flow.bots._STATE["live_at"] = time.monotonic() - 16.0
        login_flow._takeover_tick()
        bots = login_flow.bots._STATE["bots"]
        for ent in tk.S["alive"]:
            b = bots[ent]
            _d, end = login_flow.parse_loadout_block(b["af"], b["ent_at"] + 4)
            self.assertEqual(struct.unpack_from("<H", b["af"], end)[0], 0)

    def test_sentinels_hold_one_of_the_six_overlab_guns(self):
        # Nov 14, a player's report
        login_flow.bots._STATE["live_at"] = time.monotonic() - 16.0
        login_flow._takeover_tick()
        bots = login_flow.bots._STATE["bots"]
        seen = 0
        for ent, npc in tk.S["alive"].items():
            b = bots[ent]
            d, _end = login_flow.parse_loadout_block(b["af"], b["ent_at"] + 4)
            if npc["prop"].startswith(("npc_takeover_sentinel", "npc_takeover_sr")):
                # A player: K2C / P90 TR / SCAR-H sentinels, DSR-1 / L96A1 / VSS snipers
                pool = tk.SNIPER_LOADOUTS if npc["prop"].startswith("npc_takeover_sr") else tk.SENTINEL_LOADOUTS
                self.assertIn((npc["gun"], npc["skin"]), [(g, s) for g, s, _p in pool])
                self.assertEqual(d["weapons"][0][0], (npc["gun"], npc["skin"], 0))
                self.assertEqual(b["gun"], npc["gun"])          # it fires that gun
                # Nov 14, a player's loadouts: the gun's own parts
                parts = next(p for g, s, p in pool if (g, s) == (npc["gun"], npc["skin"]))
                self.assertEqual(d["weapons"][0][1], 1)
                self.assertEqual([r[:2] for r in d["weapons"][0][2] if r], [tuple(p) for p in parts])
                self.assertIn((105, 3105, 0), d["weapons"][0][2])           # EMP Bullets on every one
                seen += 1
            elif npc["prop"].startswith("npc_takeover_heavy"):
                self.assertEqual((npc["gun"], npc["skin"]), (154, 32689))     # MG3 Nuclear
                self.assertEqual(d["weapons"][0][0], (154, 32689, 0))
                self.assertEqual([r[:2] for r in d["weapons"][0][2] if r], [(11, 30072), (31, 3025), (105, 3105)])
            else:
                self.assertNotIn("skin", npc)
                self.assertEqual(d["weapons"][0][0][1], 0xFFFF)
        self.assertGreater(seen, 0)

    def test_colour_loadouts_trial(self):
        """Nov 21, a player: a loadout list per body colour (takeover.COLOUR_GROUPS): the first
        wave's sentinels, snipers and heavies carry group 1's guns with their parts; a pistol is held in the
        sidearm slot."""
        settings = login_flow.match_settings
        login_flow.match_settings = lambda: dict(settings(), takeover_colour_loadouts=True)
        login_flow.bots._STATE["live_at"] = time.monotonic() - 16.0
        login_flow._takeover_tick()
        bots = login_flow.bots._STATE["bots"]
        light, heavy, lights, heavy_loadout = tk.COLOUR_GROUPS[0]
        seen = 0
        for ent, npc in tk.S["alive"].items():
            if npc.get("char") not in light + (heavy,):
                continue
            b = bots[ent]
            d, _end = login_flow.parse_loadout_block(b["af"], b["ent_at"] + 4)
            pool = [heavy_loadout] if npc["char"] == heavy else list(lights)
            got = next(l_ for l_ in pool if (l_[0], l_[1]) == (npc["gun"], npc["skin"]))
            if npc["prop"].startswith("npc_takeover_sr"):
                self.assertIn(npc["gun"], tk.SNIPER_GUNS)
            elif npc["prop"].startswith("npc_takeover_sentinel"):
                self.assertNotIn(npc["gun"], tk.SNIPER_GUNS)
            self.assertEqual(d["weapons"][0][0], (npc["gun"], npc["skin"], 0))
            self.assertEqual([r[:2] for r in d["weapons"][0][2] if r], [tuple(p_) for p_ in got[2]])
            self.assertEqual(b["gun"], npc["gun"])
            seen += 1
        self.assertGreater(seen, 0)
        # a pistol (group 4's Desert Eagle) in the sidearm slot, held
        ent = next(iter(tk.S["alive"]))
        gold = tk.colour_loadout({"prop": "npc_takeover_sentinel_gold", "char": 10033},
                                 choice=lambda pool: next(l_ for l_ in pool if l_[0] == 185))
        self.assertEqual((gold["gun"], gold["skin"]), (185, 32035))
        out = login_flow._npc_costume(ent, dict(gold, char=10033))
        self.assertTrue(out)
        b = bots[ent]
        d, _end = login_flow.parse_loadout_block(b["af"], b["ent_at"] + 4)
        self.assertIsNone(d["weapons"][0])
        self.assertEqual(d["weapons"][1][0], (185, 32035, 0))
        self.assertEqual([r[:2] for r in d["weapons"][1][2] if r], [(21, 23075), (57, 3039), (105, 3105)])
        self.assertEqual(b["hold_slot"], 1)

    def test_parts_off_keeps_the_bare_guns(self):
        settings = login_flow.match_settings
        login_flow.match_settings = lambda: dict(settings(), takeover_parts=False, takeover_heavy_loadout=False,
                                                 takeover_sniper_loadout=False)
        self.addCleanup(setattr, login_flow, "match_settings", settings)
        login_flow.bots._STATE["live_at"] = time.monotonic() - 16.0
        login_flow._takeover_tick()
        bots = login_flow.bots._STATE["bots"]
        for ent, npc in tk.S["alive"].items():
            b = bots[ent]
            d, _end = login_flow.parse_loadout_block(b["af"], b["ent_at"] + 4)
            self.assertNotIn("parts", npc)
            self.assertEqual(d["weapons"][0][1:], [0, []])
            if npc["prop"].startswith(("npc_takeover_heavy", "npc_takeover_sr")):
                self.assertEqual(npc["gun"], tk.DATA["props"][npc["prop"]]["gun"])

    def test_overlab_off_keeps_their_own_gun(self):
        settings = login_flow.match_settings
        login_flow.match_settings = lambda: dict(settings(), takeover_overlab=False)
        self.addCleanup(setattr, login_flow, "match_settings", settings)
        login_flow.bots._STATE["live_at"] = time.monotonic() - 16.0
        login_flow._takeover_tick()
        for ent, npc in tk.S["alive"].items():
            self.assertNotIn("skin", npc)
            self.assertEqual(npc["gun"], tk.DATA["props"][npc["prop"]]["gun"])

    def test_npcs_carry_their_own_names(self):
        # Nov 14, a player's report
        login_flow.bots._STATE["live_at"] = time.monotonic() - 16.0
        login_flow._takeover_tick()
        bots = login_flow.bots._STATE["bots"]
        self.assertTrue(tk.S["alive"])
        for ent, npc in tk.S["alive"].items():
            af = bots[ent]["af"]
            n = af[5]
            name = af[6:6 + n].decode("utf-16-le")
            self.assertEqual(name, tk.npc_name(npc["prop"]))
            self.assertEqual(af[6 + n], 0)                          # no clan
            self.assertEqual(bots[ent]["name"], name)
            self.assertEqual(struct.unpack_from("<I", af, bots[ent]["ent_at"])[0], ent)
        # the game text keys (npc_property name_local), at most 10 characters
        self.assertEqual(tk.npc_name("npc_takeover_sr_holo"), "npc00011")
        self.assertEqual(tk.npc_name("npc_takeover_heavy_red"), "npc00008")
        self.assertEqual(tk.npc_name("npc_takeover_metalreaper"), "npc00009")
        self.assertTrue(all(len(n) <= 10 for _p, n in tk.NPC_NAMES))

    def test_the_overlab_pick(self):
        n = {"prop": "npc_takeover_sentinel_gold", "gun": 18}
        self.assertEqual(tk.overlab(n, lambda seq: seq[1]),
                         dict(n, gun=21, skin=30690, parts=[[18, 30691], [15, 32431], [105, 3105]]))
        h = {"prop": "npc_takeover_heavy_red", "gun": 155}
        self.assertIs(tk.overlab(h), h)
        self.assertEqual(tk.overlab(h, heavy=True)["gun"], 154)
        sr = {"prop": "npc_takeover_sr_blue", "gun": 112}
        self.assertIs(tk.overlab(sr, heavy=True), sr)
        self.assertEqual(tk.overlab(sr, lambda seq: seq[0], sniper=True),
                         dict(sr, gun=112, skin=30100, parts=[[10, 30101], [47, 3038], [105, 3105]]))
        self.assertEqual(tk.part_refs({"parts": [[9, 3010], [2, 3036]]}),
                         [(9, 3010, 0), (2, 3036, 0), None, None, None])

    def test_npcs_have_no_perks_and_the_default_card(self):
        # Nov 15, a player ("Killed By Heavy Sentinel"): a report
        login_flow.bots._STATE["live_at"] = time.monotonic() - 16.0
        login_flow._takeover_tick()
        bots = login_flow.bots._STATE["bots"]
        self.assertTrue(tk.S["alive"])
        for ent in tk.S["alive"]:
            b = bots[ent]
            d, _end = login_flow.parse_loadout_block(b["af"], b["ent_at"] + 4)
            self.assertEqual(d["x1"], [None, None, None])
            self.assertEqual(d["x2"], [None, None, None])

    def test_npc_costume_off_keeps_the_copied_block(self):
        settings = login_flow.match_settings
        login_flow.match_settings = lambda: dict(settings(), npc_costume=False)
        login_flow.bots._STATE["live_at"] = time.monotonic() - 16.0
        login_flow._takeover_tick()
        bots = login_flow.bots._STATE["bots"]
        for ent, npc in tk.S["alive"].items():
            b = bots[ent]
            d, _end = login_flow.parse_loadout_block(b["af"], b["ent_at"] + 4)
            self.assertNotEqual(d["char"][0], npc["char"])

    def test_the_zone_markers_and_banners_as_the_games_triggers(self):
        opening = login_flow.round_start(self.a)          # the round's start (its 3b 09 ...)
        start = [m for m in opening if isinstance(m, (bytes, bytearray)) and m[:9] == b"\xc4" + tk.START_TAKE_KEY]
        self.assertTrue(start, "start_take's markers in the opening")
        ents = start[0][1 + 8 + 1 + 24 + 1 + 4:]
        self.assertEqual([(ents[i:i + 8], ents[i + 8]) for i in range(0, len(ents), 9)],
                         [(tk.HUD_KEYS["a"], 1), (tk.HUD_KEYS["b"], 0), (tk.HUD_KEYS["c"], 0), (tk.HUD_KEYS["e"], 0)])
        login_flow.bots._STATE["live_at"] = time.monotonic() - 16.0
        self.a.pushed.clear()
        settings = login_flow.match_settings
        login_flow.match_settings = lambda: dict(settings(), takeover_first_countdown=False)
        login_flow._takeover_tick()
        login_flow.match_settings = settings
        names = [m[2:2 + m[1]] for m in self.sent() if m[:1] == b"\x98"]
        self.assertEqual(names, [b"ck_complete_spawn_first_trg", b"s_npc_a", b"s_npc_a", b"s_npc_a"])
        # and start_take's markers again with the first wave (Nov 15)
        again = [m for m in self.sent() if m[:9] == b"\xc4" + tk.START_TAKE_KEY]
        self.assertEqual(len(again), 1)
        ents = again[0][1 + 8 + 1 + 24 + 1 + 4:]
        self.assertEqual(ents[8], 1)                                       # zone a on
        last = [m for m in self.sent() if m[:1] == b"\x98"][-1]
        self.assertEqual(struct.unpack_from("<I", last, 2 + last[1] + 4 + 8 + 1 + 20)[0], 3)   # user_data: 3 up
        out = []
        for ent in list(tk.S["alive"]):
            login_flow.bots._kill_bot(ent, self.pa.entity, 101, time.monotonic(), out, lambda m: None)
        names = [m[2:2 + m[1]] for m in out if m[:1] == b"\x98"]
        self.assertEqual(names, [b"e_npc_a", b"e_npc_a", b"e_npc_a", b"main_t_msg0"])
        self.assertEqual(tk.S["marker"], "b")
        self.assertEqual(tk.later_msgs(time.monotonic() + 1.0), [])
        later = tk.later_msgs(time.monotonic() + tk.MSG2_AFTER_S + 0.1)
        self.assertEqual([m[2:2 + m[1]] for m in later], [b"main_t_msg0_2"])



    def test_the_first_wave_is_announced_as_the_later_ones(self):
        """Nov 15, a player's report: the trigger that brings every group
        to zone A (main_t_msg3: sentinel_spawn_a_1, the marker and banner 28)
        when the round is live, its _2 (banner 30) 14 s on, the group at 15 s."""
        login_flow.round_start(self.a)
        now = time.monotonic()
        login_flow.bots._STATE["live_at"] = now
        self.a.pushed.clear()
        login_flow._takeover_tick()
        names = [m[2:2 + m[1]] for m in self.sent() if m[:1] == b"\x98"]
        self.assertEqual(names, [b"main_t_msg3"])
        self.assertEqual(tk.S["marker"], "a")
        login_flow._takeover_tick()                                         # once
        self.assertEqual([m[2:2 + m[1]] for m in self.sent() if m[:1] == b"\x98"], names)
        self.assertEqual(tk.S["alive"], {})
        later = tk.later_msgs(now + tk.MSG2_AFTER_S + 0.1)
        self.assertEqual([m[2:2 + m[1]] for m in later], [b"main_t_msg3_2"])
        tk.S["next_at"] = time.monotonic() - 0.1                            # its 15 s are up
        self.a.pushed.clear()
        login_flow._takeover_tick()
        names = [m[2:2 + m[1]] for m in self.sent() if m[:1] == b"\x98"]
        self.assertEqual(names, [b"s_npc_a", b"s_npc_a", b"s_npc_a"])       # no second banner 30


class ColourLoadouts(unittest.TestCase):
    """Nov 21, a player: a report (takeover.COLOUR_GROUPS)"""

    def test_bodies_and_kinds(self):
        first = lambda pool: pool[0]
        self.assertEqual(tk.colour_loadout({"prop": "npc_takeover_sentinel", "char": 10007}, first)["gun"], 5)
        self.assertEqual(tk.colour_loadout({"prop": "npc_takeover_sr", "char": 10007}, first)["gun"], 112)
        self.assertEqual(tk.colour_loadout({"prop": "npc_takeover_heavy", "char": 10009})["gun"], 21)
        self.assertEqual(tk.colour_loadout({"prop": "npc_takeover_heavy_blue", "char": 10036})["skin"], 30027)
        # a group with no sniper rifle: its snipers take any of its guns
        sr = tk.colour_loadout({"prop": "npc_takeover_sr_red", "char": 10027}, first)
        self.assertEqual((sr["gun"], sr["skin"]), (10, 31471))
        # !robots: any of the group's guns, the shooter bodies too
        rb = tk.colour_loadout({"prop": "npc_takeover_sentinel", "char": 10034, "robot": True}, lambda p: p[-1])
        self.assertEqual(rb["gun"], 112)
        for npc in ({"prop": tk.REAPER, "char": 10005}, {"prop": tk.BOMBER, "char": 10015}, {"prop": "x"}):
            self.assertEqual(tk.colour_loadout(dict(npc)), npc)

    def test_every_loadout_has_emp_bullets_and_three_parts(self):
        for light, heavy, lights, heavy_loadout in tk.COLOUR_GROUPS:
            self.assertEqual(len(light), 2)
            for gun, skin, parts in list(lights) + [heavy_loadout]:
                self.assertEqual(len(parts), 3)
                self.assertEqual(parts[-1], tk.EMP_BULLETS)
                self.assertGreater(skin, 20000)


class CoinValues(unittest.TestCase):
    def test_values_and_sizes(self):
        self.assertEqual([tk.coin_value(p) for p in ("npc_takeover_sentinel_red", "npc_takeover_sr", "npc_takeover_heavy_gold",
                                                     tk.BOMBER, tk.REAPER, "npc_takeover_dropbot", "x")],
                         [1, 1, 2, 3, 10, 4, 1])
        self.assertEqual(tk.coin_value("npc_takeover_heavy_gold", {"npc_takeover_heavy": 5, "npc_takeover_heavy_gold": 7}), 7)
        self.assertEqual([tk.coin_item(v) for v in (1, 2, 3, 4, 10)], [7007, 7008, 7009, 7010, 7011])


class DropBots(unittest.TestCase):
    def test_a_group_gets_one_the_reapers_never(self):
        groups = {g["group"]: g for g in tk.DATA["groups"]}
        one = tk.spawns(groups[1], dropbot_rate=1.0)
        self.assertEqual([n["prop"] for n in one].count(tk.DROPBOT), 1)
        self.assertFalse([n for n in tk.spawns(groups[4], bombers=True, dropbot_rate=1.0) if n["prop"] == tk.DROPBOT])
        self.assertFalse([n for n in tk.spawns(groups[1]) if n["prop"] == tk.DROPBOT])
        self.assertEqual(tk.npc_name(tk.DROPBOT), "npc00033")
        self.assertEqual(tk.coin_value(tk.DROPBOT), 4)


class HealthV2(unittest.TestCase):
    """Nov 21, a player's report """

    def test_table(self):
        self.assertIs(tk.hp_table({"takeover_hp_v2": True, "takeover_hp": False}), tk.HP_V2)
        self.assertIs(tk.hp_table({}), tk.HP)
        self.assertIsNone(tk.hp_table({"takeover_hp": False}))
        for c in ("", "_blue", "_holo"):
            self.assertEqual(tk.HP_V2["npc_takeover_sentinel" + c], 150.0)
            self.assertEqual(tk.HP_V2["npc_takeover_sr" + c], 150.0)
            self.assertEqual(tk.HP_V2["npc_takeover_heavy" + c], 300.0)
        self.assertEqual(tk.HP_V2[tk.REAPER], 1800.0)
        self.assertEqual(tk.HP_V2[tk.BOMBER], 100.0)

    def test_spawns(self):
        groups = {g["group"]: g for g in tk.DATA["groups"]}
        for g in groups.values():
            for n in tk.spawns(g, bombers=True, hp=tk.HP_V2, dropbot_rate=1.0):
                self.assertEqual(n["hp"], tk.HP_V2[n["prop"]], n["prop"])
                self.assertGreater(n["game_hp"], 0.0)


class Leash(unittest.TestCase):
    """Nov 21, a player's report """

    def setUp(self):
        b = login_flow.bots
        saved_nav, saved = dict(b._NAV), {k: b._STATE.get(k) for k in ("npc_leash", "npc_home_far")}
        self.addCleanup(lambda: (b._NAV.clear(), b._NAV.update(saved_nav), b._STATE.update(saved)))
        b._NAV["nodes"] = [[x * 100.0, 0.0, 0.0] for x in range(12)]

    def test_cut_at_the_leash(self):
        b = login_flow.bots
        b._STATE.update(npc_leash=True, npc_home_far=500.0)
        bot = {"npc": "npc_takeover_sentinel", "home": [0.0, 0.0, 0.0]}
        self.assertEqual(b._leash(bot, [2, 4, 5, 6, 8]), [2, 4, 5])
        self.assertEqual(b._leash(dict(bot, bomber=True), [2, 6, 8]), [2, 6, 8])
        self.assertEqual(b._leash({"home": [0.0, 0.0, 0.0]}, [6, 8]), [6, 8])      # not an NPC
        b._STATE.update(npc_leash=False)
        self.assertEqual(b._leash(bot, [2, 6, 8]), [2, 6, 8])


class MadeZones(unittest.TestCase):
    """Nov 21, a player: a map with no sz_take zones never got a Sentinel (Island then; Dec 13 Island's real zones were
    found in the current map file, so the test uses Paloo, which has none)"""

    def test_zones_from_the_paths(self):
        saved = dict(login_flow.bots._NAV)
        self.addCleanup(lambda: (login_flow.bots._NAV.clear(), login_flow.bots._NAV.update(saved)))
        login_flow.bots._NAV.clear()
        login_flow.bots._NAV["nodes"] = [[x * 500.0, 0.0, z * 500.0] for x in range(-6, 7) for z in range(-6, 7)]
        login_flow._made_zones.clear()
        zs = {lt: login_flow._made_zone(1027, lt) for lt in "abce"}
        self.assertEqual(zs["e"]["pos"][::2], [0.0, 0.0])
        for lt in "abc":
            self.assertGreater(max(abs(zs[lt]["pos"][0]), abs(zs[lt]["pos"][2])), 2000.0)
        self.assertEqual(len({tuple(z["pos"]) for z in zs.values()}), 4)
        cur = login_flow.current_map
        self.addCleanup(setattr, login_flow, "current_map", cur)
        login_flow.current_map = lambda: 1027
        self.assertIsNone(tk.zone(1027, "a"))
        ms = login_flow.match_settings
        self.addCleanup(setattr, login_flow, "match_settings", ms)
        self.assertEqual(login_flow._takeover_spots("a", 3), [])                 # off: none, as before
        login_flow.match_settings = lambda: dict(ms(), takeover_any_map_zones=True)
        spots = login_flow._takeover_spots("a", 3)
        self.assertEqual(len(spots), 3)
        for p in spots:
            self.assertLessEqual(abs(p[0] - zs["a"]["pos"][0]), login_flow.MADE_ZONE_HALF)


class TakeoverMeleeKinds(unittest.TestCase):
    def test_karambits_by_kind(self):
        self.assertEqual(tk.melee_for("npc_takeover_sentinel"), (197, 30668))
        self.assertEqual(tk.melee_for("npc_takeover_sr_gold"), (197, 30668))
        self.assertEqual(tk.melee_for("npc_takeover_heavy"), (197, 30667))
        self.assertEqual(tk.melee_for("npc_takeover_heavy_red"), (197, 30667))


if __name__ == "__main__":
    unittest.main()
