# SPDX-License-Identifier: AGPL-3.0-only
"""Search and Destroy rounds (sightline_dev/snd.py) without a game client."""

from pathlib import Path
import struct
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sightline_dev import login_flow  # noqa: E402
try:  # the round thread off while this module drives SND by hand
    from quiet_pumps import setUpModule, tearDownModule  # noqa: E402,F401
except ImportError:
    from tests.quiet_pumps import setUpModule, tearDownModule  # noqa: E402,F401

snd = login_flow.snd
bots = login_flow.bots

# The client's plant request from a player's 01.rep (site A)
# the game's own (official and our players': 105-byte bodies, snd.PLANT_*_BODIES)
CHECK_START = bytes.fromhex(
    "9819636865636b5f73746172745f696e7374616c6c5f64656d5f61145b060000494c8814304ea006145b060000000000"
    "02000000000000000000000000000000010700000000000000c9384e6000000000644430c874000040160511304e9000"
    "00403a4b400e8d9401004002c4400e8d94008c11900039490da2004323910039490da200")
CHECK_FINISH = bytes.fromhex(
    "981a636865636b5f66696e6973685f696e7374616c6c5f64656d5f61145b060000494c8814304ea000145b060079ff07"
    "0003000000010000000000000000000000010700000000000000c9384e6000000000644430c874000040160511304e90"
    "0000403a4b400e8d9401004002c4400e8d94008c11900039490da2004323910039490da200")


class P:
    def __init__(self, entity):
        self.entity = entity


def names(msgs):
    return [m[2:2 + m[1]].decode() for m in msgs if m[:1] == b"\x98"]


class SndRounds(unittest.TestCase):
    def setUp(self):
        # these were written with the round's bomb handed to the first attacker
        # (since Nov 15 it lies on the ground: BombOnTheGround)
        p = mock.patch.object(snd, "_bomb_on_ground", lambda: False)
        p.start()
        self.addCleanup(p.stop)
        bots._STATE["bots"] = {0x2001: {"hp": 100, "team": 0, "block": None},
                               0x2002: {"hp": 100, "team": 1, "block": None}}
        bots._PLAYERS.clear()
        bots._PLAYERS[0x401] = {"hp": 100, "team": 0, "dead": False}
        bots._STATE["live_at"] = 0.0
        self.players = [P(0x401)]
        self.sent = []

    def tick(self, now):
        return snd.tick(self.players, lambda e, pos=None: [b"\x8d" + struct.pack("<BI", 0, e)], self.sent.extend, now)

    def test_a_start_countdown_holds_round_one(self):
        """Nov 29, the owner: PUG matches went live at once without a countdown."""
        out = snd.start_match(self.players, now=0.0, countdown=10)
        self.assertFalse(any(m[:1] == b"\xb5" for m in out))            # no bomb yet
        self.assertEqual(snd.S["phase"], "prepare")
        self.assertAlmostEqual(snd.countdown_left(now=3.0), 7.0)
        self.assertTrue(bots._STATE["paused"])
        self.assertEqual(self.tick(5.0), [])                              # still counting down
        live = self.tick(10.01)
        self.assertEqual(live[0], b"\x3b\x0a")                         # everyone live at once
        self.assertEqual(snd.S["phase"], "live")
        self.assertIsNone(snd.countdown_left(now=10.5))
        self.assertFalse(bots._STATE["paused"])
        # no countdown: live at once, as before
        out = snd.start_match(self.players, now=0.0)
        self.assertEqual(snd.S["phase"], "live")
        self.assertIsNone(snd.countdown_left(now=0.5))

    def test_carrier_dies_and_bomb_is_picked_up(self):
        """The bomb drops where its carrier fell, a new field object any
        attacker can pick up; defenders can't (Oct 24 report)."""
        bots._PLAYERS[0x402] = {"hp": 100, "team": 0, "dead": False}
        bots._PLAYERS[0x403] = {"hp": 100, "team": 1, "dead": False}
        snd.start_match(self.players, now=0.0)
        self.assertEqual(snd.S["carrier"], 0x401)
        bots._PLAYERS[0x401]["pos"] = [-1429, 407, 2301]
        self.assertEqual(snd.on_death(0x402, 0x2002), [])        # not the carrier
        out = snd.on_death(0x401, 0x2002)
        self.assertEqual(len(out), 1)
        b1 = out[0]
        self.assertEqual(b1[:4], bytes.fromhex("b100f800"))
        obj = struct.unpack_from("<I", b1, 15)[0]
        self.assertNotEqual(obj, snd.bomb_object_id())
        self.assertEqual(struct.unpack_from("<3h", b1, 19), (-1429, 407, 2301))
        self.assertEqual(len(b1), len(snd.BOMB_FIELD_OBJECT))
        self.assertIsNone(snd.S["carrier"])
        pick = b"\xb3" + struct.pack("<I", obj)
        self.assertEqual(snd.on_pickup(0x403, pick), [])          # a defender
        got = snd.on_pickup(0x402, pick)
        self.assertEqual(got[0][:1], b"\xb5")
        self.assertEqual(got[1], b"\xb4" + struct.pack("<II", 0x402, obj))
        self.assertEqual(snd.S["carrier"], 0x402)
        self.assertEqual(snd.on_pickup(0x401, pick), [])          # already taken
        # the death hook is registered
        self.assertIn("snd", bots._STATE["death_hooks"])

    def test_plant_and_explode(self):
        out = snd.start_match(self.players, now=0.0)
        b5 = next(m for m in out if m[:1] == b"\xb5")
        self.assertEqual(b5[:1], b"\xb5")                    # bomb to the attacker (team 0)
        self.assertEqual(struct.unpack_from("<H", b5, 6)[0], 248)
        r = snd.on_trigger(CHECK_START, now=10.0)
        self.assertEqual(names(r), ["start_install_dem_a"])
        self.assertEqual(len(snd.map_reset()), 236)              # Airport round reset
        self.assertEqual(r[1][:9], bytes.fromhex("c400494c8814304ea0"))
        r = snd.on_trigger(CHECK_FINISH, now=15.0)
        self.assertEqual(names(r), ["destructible_inst_a_sde1", "start_wait_inst_a_lp",
                                    "act_trg_inst_a_sat1", "main_inst_a_s", "install_dem_a"])
        d0 = next(m for m in r if m[:1] == b"\xd0")
        self.assertEqual(d0[26:34], bytes.fromhex("00494c8814304ea0"))   # site A + bomb
        self.assertEqual(d0[:1], b"\xd0")
        self.assertEqual(struct.unpack_from("<i", d0, 22)[0], 0)  # bomb clock running
        self.assertEqual(names(self.tick(30.0)), ["destructible_inst_a_lpde1", "main_inst_a_lp",
                                                  "end_wait_inst_a_lp", "on_wait_inst_a_lp"])
        r = self.tick(55.1)
        self.assertEqual(names(r), ["check_demolition_dem_a"])
        self.assertIn(b"\x3b\x0c", r)
        c6 = r[-1]
        self.assertEqual(c6[0], 0xC6)
        self.assertEqual(c6[1], 0)                               # attackers win
        self.assertEqual(struct.unpack_from("<II", c6, 2), (1, 0))
        self.assertEqual(c6[10], snd.REASON_INSTALL)

    def test_a_plant_scores_for_the_attacking_team(self):
        """Dec 8 (gamemode_snd.lua team_add_point_by_install_bomb; official cd 43/44 +50 to each attacker, the
        planter's own cd 29/44 +100)."""
        pops = []
        saved = bots._STATE.get("capture_reward_hook")
        bots._STATE["capture_reward_hook"] = lambda ent, msg: pops.append((ent, msg))
        self.addCleanup(bots._STATE.__setitem__, "capture_reward_hook", saved)
        bots._STATS.clear()
        bots._STATE["bots"][0x2001]["id"] = struct.pack("<I", 0x9001)
        bots._STATE["bots"][0x2002]["id"] = struct.pack("<I", 0x9002)
        snd.start_match(self.players, now=0.0)
        snd.on_trigger(CHECK_START, now=10.0)
        snd.on_trigger(CHECK_FINISH, now=15.0)
        kinds = sorted(struct.unpack_from("<IHHI", m, 1)[::3] for e, m in pops if e == 0x401)
        self.assertIn((43, 50), kinds)
        self.assertEqual(bots._STATS[bots._stat_key(0x2001)]["score"], 50)            # the attacking bot too
        self.assertNotIn(bots._stat_key(0x2002), {k for k, v in bots._STATS.items() if v.get("score")})
        mine = bots._STATS[bots._stat_key(0x401)]["score"]
        self.assertIn(mine, (50, 150))                                                  # 150 when it's their plant

    def test_last_round_result_setting(self):
        """Nov 21, a player (Airport): a 5-0 win showed EDEN 4 on
        the board; the round score is FinishRound c6's alone. With
        "snd_last_round_result" the deciding round gets its c6 (final score,
        no side swap) and the victory screen after the round result's time."""
        snd.start_match(self.players, now=0.0)
        snd.S["score"] = {0: 8, 1: 0}
        for b in bots._STATE["bots"].values():
            if b["team"] == 1:
                b["hp"] = 0
        with mock.patch.object(login_flow, "match_settings", return_value={"snd_last_round_result": True,
                                                                          "snd_official_match_end": False}):
            r = self.tick(1.0)
            self.assertEqual(r[-2], b"\x3b\x0c")
            self.assertEqual(r[-1][:10], b"\xc6" + struct.pack("<BII", 0, 9, 0))
            self.assertEqual(r[-1][-1], 0)                    # no side swap after the last round
            self.assertNotIn(b"\x3b\x0e", r)
            self.assertEqual(snd.S["phase"], "ended")
            self.assertTrue(snd.decided())
            self.assertNotIn(b"\x3b\x0e", self.tick(1.0 + snd.ROUND_RESTART_SECONDS - 0.1))
            self.assertEqual(self.tick(1.0 + snd.ROUND_RESTART_SECONDS), [b"\x3b\x0e"])
            self.assertEqual(self.tick(1.0 + snd.ROUND_RESTART_SECONDS + snd.FINAL_SCREEN_SECONDS), [b"\x3b\x10"])
        with mock.patch.object(login_flow, "match_settings", return_value={}):
            self.assertFalse(snd.last_round_result())

    def test_elimination_rounds_to_nine_and_side_swap(self):
        snd.start_match(self.players, now=0.0)
        t = 1.0
        sides = []
        for _ in range(30):
            bots._STATE["bots"][next(iter(bots._STATE["bots"]))]["hp"] = 0   # someone dies
            for ent, b in bots._STATE["bots"].items():
                if b["team"] == 1:
                    b["hp"] = 0
            r = self.tick(t)
            if snd.S["phase"] == "finishing":
                # the deciding round: the victory screen at once, the podium
                # 0.3 s later (official); just before the victory screen the
                # round score in a c6 with no round board (byte 11 = 1)
                self.assertEqual(r[-3], b"\x3b\x0c")
                self.assertEqual(r[-1], b"\x3b\x0e")
                self.assertEqual(r[-2][:2] + r[-2][11:12], b"\xc6\x00\x01")
                self.assertEqual(struct.unpack_from("<I", r[-2], 2)[0], 9)
                self.assertEqual(len([m for m in r if m[:1] == b"\xc6"]), 1)
                self.assertEqual(self.tick(t + 0.2), [])
                self.assertEqual(self.tick(t + 0.35), [b"\x3b\x10"])
                break
            t += 7.0
            r += self.tick(t)                      # restart
            for m in r:
                if m[:1] == b"\xc5" and len(m) == 3:
                    sides.append(m[1:3].hex())
            for b in bots._STATE["bots"].values():
                b["hp"] = 100
            t += 2.0
            r += self.tick(t)                      # live again, or finishing
            if snd.S["phase"] in ("finishing", "done"):
                break
        self.assertEqual(max(snd.S["score"].values()), 9)
        self.assertEqual(sides[:8], ["0000", "0000", "0000", "0101", "0100", "0100", "0100", "0001"])
        self.assertEqual(snd.S["phase"], "done")

    def test_a_bot_defuses_the_bomb(self):
        """Oct 30 (a player): bots never defused a planted bomb. A defending
        bot at the bomb defuses it in 7 s, with the player's messages."""
        bots._PIDS[0x401] = 0x065B14                  # the planter of CHECK_FINISH
        self.addCleanup(bots._PIDS.pop, 0x401, None)
        bots._PLAYERS[0x401]["pos"] = [1000, 400, 2000]
        bots._STATE["bots"][0x2002].update(id=struct.pack("<I", 0x7702), pos=[3000, 400, 2000])
        snd.start_match(self.players, now=0.0)
        snd.on_trigger(CHECK_START, now=10.0)
        with mock.patch.object(bots, "_now_ms", lambda: 0x3FB661B5):
            out = snd.on_trigger(CHECK_FINISH, now=15.0)
        # the server's clock at the plant, in place of the game's (official)
        self.assertEqual(struct.unpack_from("<I", snd.S["planted_body"], 13)[0], 0x3FB661B5)
        self.assertEqual(struct.unpack_from("<I", out[0], 1 + 13)[0], 0x3FB661B5)
        self.assertEqual(snd.S["bomb_pos"], [1000.0, 400.0, 2000.0])
        self.assertEqual(names(self.tick(16.0)), [])                   # the bot is far away
        self.assertEqual(bots._STATE["objective"], [1000.0, 400.0, 2000.0])   # so it heads there
        bots._STATE["bots"][0x2002]["pos"] = [1100, 400, 2050]
        r = self.tick(17.0)
        self.assertEqual(names(r), ["start_defuse_bomb_a"])
        self.assertEqual(r[0][2 + r[0][1]:][:4], struct.pack("<I", 0x7702))   # the bot defuses
        # Oct 31 (a player: a bot's defuse stopped the bomb music): the body a
        # player's game sends, its id at +29 and the defusing flags set
        planted = snd.S["planted_body"]
        c4 = r[0][2 + r[0][1]:][4:]
        self.assertEqual(c4[29:33], struct.pack("<I", 0x7702))
        self.assertEqual((c4[91], c4[100]), (1, 1))
        self.assertEqual(c4[:29], planted[:29])                         # team, planter, clock, state kept
        self.assertNotIn("defuse_bomb_a", names(self.tick(23.0)))      # 6 s: not yet
        r = self.tick(24.1)
        self.assertEqual(names(r), ["defuse_bomb_a"])
        t98 = next(m for m in r if m[:1] == b"\x98")
        c4 = t98[2 + t98[1]:][4:]
        self.assertEqual(c4[8], 1 - planted[8])                         # the defuser's team
        self.assertEqual(c4[9:13], struct.pack("<I", 0x7702))
        self.assertEqual(struct.unpack_from("<I", c4, 17)[0], snd.STATE_DEFUSED)
        self.assertEqual((c4[91], c4[100]), (0, 0))                      # cleared, as officially
        c6 = r[-1]
        self.assertEqual((c6[0], c6[1], c6[10]), (0xC6, 1, snd.REASON_DEFUSE))   # defenders win
        self.assertIsNone(bots._STATE["objective"])

    def test_no_bot_defuse_over_a_players(self):
        """Nov 4, a player's report. A player's start holds the bomb; a bot that was
        at it gives way."""
        bots._PIDS[0x401] = 0x065B14
        self.addCleanup(bots._PIDS.pop, 0x401, None)
        bots._PLAYERS[0x401]["pos"] = [1000, 400, 2000]
        bots._STATE["bots"][0x2002].update(id=struct.pack("<I", 0x7702), pos=[1100, 400, 2050])
        snd.start_match(self.players, now=0.0)
        snd.on_trigger(CHECK_START, now=10.0)
        snd.on_trigger(CHECK_FINISH, now=15.0)
        planted = snd.S["planted_body"]
        me = struct.pack("<I", 0x0123ABCD)
        start = snd._trigger_payload("check_start_defuse_bomb_a", me + planted)
        snd.on_trigger(start, now=15.5)                  # a player starts defusing first
        for t in (16.0, 18.0, 21.0):
            self.assertNotIn("start_defuse_bomb_a", names(self.tick(t)))
        # the player lets go: the bot may take over
        snd.on_trigger(snd._trigger_payload("check_cancel_defuse_bomb_a", me + planted), now=21.5)
        self.assertEqual(names(self.tick(22.0)), ["start_defuse_bomb_a"])
        # and a player who starts while a bot is at it takes it over
        snd.on_trigger(start, now=23.0)
        self.assertIsNone(snd.S["bot_defuser"])
        self.assertNotIn("defuse_bomb_a", names(self.tick(30.0)))

    def test_a_bot_killed_while_defusing_stops(self):
        bots._PIDS[0x401] = 0x065B14
        self.addCleanup(bots._PIDS.pop, 0x401, None)
        bots._PLAYERS[0x401]["pos"] = [1000, 400, 2000]
        bots._STATE["bots"][0x2002].update(id=struct.pack("<I", 0x7702), pos=[1000, 400, 2100])
        snd.start_match(self.players, now=0.0)
        snd.on_trigger(CHECK_START, now=10.0)
        snd.on_trigger(CHECK_FINISH, now=15.0)
        self.assertEqual(names(self.tick(16.0)), ["start_defuse_bomb_a"])
        bots._STATE["bots"][0x2002]["hp"] = 0
        bots._STATE["bots"][0x2003] = {"hp": 100, "team": 1, "block": None, "pos": [0, 0, 0]}   # one defender left
        r = self.tick(18.0)
        self.assertEqual(names(r), ["cancel_defuse_bomb_a"])
        self.assertEqual(snd.S["phase"], "live")
        # official cancels: the defuser cleared, +91 / +100 kept at 1 (the
        # bomb music goes on; Oct 31, a player)
        c4 = r[0][2 + r[0][1]:][4:]
        self.assertEqual(c4[29:33], bytes(4))
        self.assertEqual((c4[91], c4[100]), (1, 1))
        self.assertEqual(r[-1][1:], c4)

    def test_bots_go_after_a_dropped_bomb_with_players_attacking(self):
        """Nov 4, a player: attacking bots should go after a dropped bomb (they
        only did with no attacking player alive)."""
        bots._PLAYERS[0x401]["team"] = 0                  # the player attacks too
        snd.start_match(self.players, now=0.0)
        snd.S.update(carrier=None, bomb_obj=0x9999, bomb_drop_pos=[700.0, 400.0, -300.0], dropped_at=-100.0)
        bots._STATE["objective"] = None
        self.tick(1.0)
        self.assertEqual(bots._STATE["objective"], [700.0, 400.0, -300.0])

    def test_a_bot_stops_defusing_for_an_enemy_in_sight(self):
        """Nov 21, a player: bots stop planting / defusing when they see an
        enemy ("bots_act_break_on_enemy"): the defuse is cancelled as a
        player's, and no bot starts one again while fighting or for
        ACT_RETRY_SECONDS."""
        bots._PIDS[0x401] = 0x065B14
        self.addCleanup(bots._PIDS.pop, 0x401, None)
        saved = bots._STATE.get("act_break_on_enemy")
        self.addCleanup(bots._STATE.__setitem__, "act_break_on_enemy", saved)
        bots._STATE["act_break_on_enemy"] = True
        bots._PLAYERS[0x401]["pos"] = [1000, 400, 2000]
        bot = bots._STATE["bots"][0x2002]
        bot.update(id=struct.pack("<I", 0x7702), pos=[1100, 400, 2050])
        snd.start_match(self.players, now=0.0)
        snd.on_trigger(CHECK_START, now=10.0)
        snd.on_trigger(CHECK_FINISH, now=15.0)
        self.assertEqual(names(self.tick(17.0)), ["start_defuse_bomb_a"])
        self.assertTrue(bot.get("acting"))
        bots.bomb_out_of_hand(0x2002)                 # bots.combat_tick: an enemy in front of it
        bot["target"] = 0x401
        self.assertEqual(names(self.tick(17.5)), ["cancel_defuse_bomb_a"])
        self.assertIsNone(snd.S["bot_defuser"])
        self.assertNotIn("start_defuse_bomb_a", names(self.tick(21.0)))    # fighting
        bot["target"] = None
        self.assertIn("start_defuse_bomb_a", names(self.tick(21.5)))       # clear, 4 s later: again

    def test_a_bot_carries_and_plants_the_bomb(self):
        """Oct 30 (a player): with no player attacking nobody planted. A bot
        gets the bomb, goes to a site and plants it in 5 s with a player's
        messages; killed on the way, it drops it for another bot."""
        from unittest import mock
        bots._PLAYERS[0x401]["team"] = 1                  # the player defends
        bots._STATE["bots"][0x2001].update(id=struct.pack("<I", 0x7701), pos=[0, 400, 0])
        bots._STATE["bots"][0x2003] = {"hp": 100, "team": 0, "block": None, "id": struct.pack("<I", 0x7703),
                                       "pos": [5000, 400, 5000]}
        sites = {"a": [1000, 400, 2000], "b": [-3000, 400, 0]}
        with mock.patch.dict(snd.SND_MAPS, {"1017": dict(snd.SND_MAPS.get("1017", {}), sites=sites)}):
            out = snd.start_match(self.players, now=0.0)
            c = snd.S["carrier"]
            self.assertIn(c, (0x2001, 0x2003))
            self.assertIn(b"\xb4" + struct.pack("<II", c, snd.bomb_object_id()), out)
            site = snd.S["bot_site"]
            spot = sites[site]
            self.assertEqual(self.tick(1.0), [])
            self.assertEqual(bots._STATE["objective"], spot)          # off to the site
            # killed on the way: the bomb drops, the other bot picks it up
            bots._STATE["bots"][c]["pos"] = [10, 400, 10]
            bots._STATE["bots"][c]["hp"] = 0
            other = 0x2003 if c == 0x2001 else 0x2001
            bots._STATE["bots"][other]["pos"] = [60, 400, 60]
            dropped = snd.on_death(c, 0x401)
            self.assertEqual(dropped[0][:2], b"\xb1\x00")
            got = self.tick(1.5)
            self.assertEqual(got[1], b"\xb4" + struct.pack("<II", other, struct.unpack_from("<I", dropped[0], 15)[0]))
            self.assertEqual(snd.S["carrier"], other)
            # at the site: 5 s of planting, then the bomb is down
            bots._STATE["bots"][other]["pos"] = [spot[0] + 100, spot[1], spot[2]]
            r = self.tick(10.0)
            self.assertEqual(names(r), ["start_install_dem_" + site])
            self.assertEqual(r[0][2 + r[0][1]:][:4], struct.pack("<I", 0x7703 if other == 0x2003 else 0x7701))
            self.assertNotIn("install_dem_" + site, names(self.tick(14.0)))
            r = self.tick(15.1)
            self.assertIn("install_dem_" + site, names(r))
            self.assertIsNotNone(snd.S["planted_at"])
            self.assertEqual(snd.S["site"], site)
            self.assertEqual(snd.S["bomb_pos"][0], float(bots._STATE["bots"][other]["pos"][0]))

    def test_timeout_goes_to_defenders(self):
        snd.start_match(self.players, now=0.0)
        r = self.tick(121.0)
        self.assertEqual(r[-1][1], 1)
        self.assertEqual(r[-1][10], snd.REASON_TIMEOUT)

    def tearDown(self):
        snd.reset()
        bots.RESPAWN = True
        bots._STATE["paused"] = False
        bots._STATE["finished"] = False


class BombEdgeCases(unittest.TestCase):
    """Oct 24 review of the bomb drop: the bomb must not vanish (class change,
    a carrier who leaves) nor come back after a plant or a round's end."""
    tick = SndRounds.tick

    def setUp(self):
        SndRounds.setUp(self)
        bots._PLAYERS[0x402] = {"hp": 100, "team": 0, "dead": False, "pos": [10, 20, 30]}
        bots._PLAYERS[0x403] = {"hp": 100, "team": 1, "dead": False}
        self.players = [P(0x401), P(0x402), P(0x403)]
        snd.start_match(self.players, now=0.0)
        self.assertEqual(snd.S["carrier"], 0x401)
        self.addCleanup(snd.reset)

    def test_the_carrier_keeps_their_class_until_next_round(self):
        import time
        for e in (0x401, 0x402):
            bots._PLAYERS[e].update(spawned_at=time.monotonic(), start=None)
        self.assertFalse(login_flow._class_swap_now(0x401))
        self.assertTrue(login_flow._class_swap_now(0x402))

    def test_a_renamed_carrier_still_drops_it(self):
        bots._RENAMED[0x401] = 0x481
        self.addCleanup(bots._RENAMED.pop, 0x401, None)
        bots._PLAYERS[0x481] = {"hp": 0, "team": 0, "dead": True, "pos": [1, 2, 3]}
        out = snd.on_death(0x481, 0x2002)
        self.assertEqual(len(out), 1)
        self.assertEqual(struct.unpack_from("<3h", out[0], 19), (1, 2, 3))

    def test_a_carrier_who_leaves_drops_it(self):
        self.players = [P(0x402), P(0x403)]
        bots._PLAYERS.pop(0x401)
        out = self.tick(5.0)
        b1 = [m for m in out if m[:4] == bytes.fromhex("b100f800")]
        self.assertEqual(len(b1), 1)
        self.assertIsNone(snd.S["carrier"])
        obj = struct.unpack_from("<I", b1[0], 15)[0]
        self.assertEqual(snd.on_pickup(0x402, b"\xb3" + struct.pack("<I", obj))[1],
                         b"\xb4" + struct.pack("<II", 0x402, obj))

    def test_no_bomb_after_the_plant_or_the_round(self):
        snd.on_trigger(CHECK_START, now=10.0)
        snd.on_trigger(CHECK_FINISH, now=15.0)
        self.assertIsNone(snd.S["carrier"])
        self.assertEqual(snd.on_death(0x401, 0x2002), [])
        self.tick(60.0)                                   # the bomb goes off
        self.assertEqual(snd.S["phase"], "ended")
        self.assertEqual(snd.on_death(0x401, 0x2002), [])  # killed in the 6 s after

    def test_the_drop_key_puts_the_bomb_down(self):
        """Oct 26: DropItem df 06 00 from the carrier; official: the bomb on
        the ground (b1 with the dropper's id), nobody gets it for a second."""
        import time
        bots._PLAYERS[0x401]["pos"] = [7, 8, 9]
        self.assertEqual(snd.on_drop(0x402), [])               # not the carrier
        out = snd.on_drop(0x401)
        self.assertEqual(len(out), 1)
        self.assertEqual(struct.unpack_from("<3h", out[0], 19), (7, 8, 9))
        self.assertEqual(struct.unpack_from("<I", out[0], 37)[0], 0x401)
        self.assertIsNone(snd.S["carrier"])
        self.assertEqual(snd.on_drop(0x401), [])               # only once
        obj = struct.unpack_from("<I", out[0], 15)[0]
        b3 = b"\xb3" + struct.pack("<I", obj)
        self.assertEqual(snd.on_pickup(0x401, b3), [])          # straight back: no
        snd.S["dropped_at"] = time.monotonic() - 1.1
        self.assertEqual(snd.on_pickup(0x401, b3)[1], b"\xb4" + struct.pack("<II", 0x401, obj))

    def test_a_dropped_bomb_is_gone_at_the_round_end(self):
        bots._PLAYERS[0x401]["pos"] = [5, 5, 5]
        obj = struct.unpack_from("<I", snd.on_death(0x401, 0x2002)[0], 15)[0]
        snd._end_round(1, snd.REASON_KILL, 20.0)
        self.assertEqual(snd.on_pickup(0x402, b"\xb3" + struct.pack("<I", obj)), [])

    def test_only_the_lying_bomb_can_be_picked_up(self):
        bots._PLAYERS[0x401]["pos"] = [5, 5, 5]
        snd.on_death(0x401, 0x2002)
        start = b"\xb3" + struct.pack("<I", snd.bomb_object_id())
        self.assertEqual(snd.on_pickup(0x402, start), [])   # the round-start id

    def test_the_round_bomb_id_comes_from_the_object_counter(self):
        self.assertEqual(snd.bomb_object_id(), bots._STATE["object"])


class PauseDoesNotOutliveSnd(unittest.TestCase):
    """Oct 23: the last SND round left the bots paused and every Team
    Deathmatch afterwards had bots that never fired."""

    def test_reset_unpauses(self):
        bots._STATE["paused"] = True          # as the last round's end leaves it
        snd.reset()                           # round_start of a non-SND match
        self.assertFalse(bots._STATE["paused"])

    def test_setup_unpauses(self):
        bots._STATE["paused"] = True
        bots.setup([], [], {}, lambda af: 0, lambda b, o: o)
        self.assertFalse(bots._STATE["paused"])



class BombOnTheGround(unittest.TestCase):
    """Nov 15, a player: a report (official: 96 of 96 round starts put
    it down with no owner; the first attacker over it took it 1-22 s later)."""
    tick = SndRounds.tick

    def setUp(self):
        bots._STATE["bots"] = {0x2002: {"hp": 100, "team": 1, "block": None}}
        bots._PLAYERS.clear()
        bots._PLAYERS[0x401] = {"hp": 100, "team": 0, "dead": False}
        bots._PLAYERS[0x403] = {"hp": 100, "team": 1, "dead": False}
        bots._STATE["live_at"] = 0.0
        self.players = [P(0x401), P(0x403)]
        self.sent = []
        self.addCleanup(snd.reset)

    def test_it_lies_there_until_an_attacker_takes_it(self):
        out = snd.start_match(self.players, now=0.0)
        b1 = [m for m in out if m[:1] == b"\xb1"]
        self.assertEqual(len(b1), 1)
        self.assertEqual(struct.unpack_from("<I", b1[0], 37)[0], 0)            # no owner
        self.assertFalse(any(m[:1] in (b"\xb5", b"\xb4") for m in out))       # nobody holds it
        self.assertIsNone(snd.S["carrier"])
        obj = struct.unpack_from("<I", b1[0], 15)[0]
        self.assertEqual(snd.on_pickup(0x403, b"\xb3" + struct.pack("<I", obj)), [])   # defender: no
        got = snd.on_pickup(0x401, b"\xb3" + struct.pack("<I", obj))
        self.assertEqual([m[:1] for m in got], [b"\xb5", b"\xb4"])
        self.assertEqual(snd.S["carrier"], 0x401)
        self.assertEqual(snd.S["bomb_drop_pos"], [float(v) for v in struct.unpack_from("<3h", b1[0], 19)])

    def test_the_bots_leave_it_to_the_players_a_while(self):
        import time
        bots._STATE["bots"][0x2003] = {"hp": 100, "team": 0, "block": None}
        out = snd.start_match(self.players, now=0.0)
        bots._STATE["bots"][0x2003]["pos"] = list(snd.S["bomb_drop_pos"])        # standing on it
        now = time.monotonic()
        self.assertEqual(snd._bot_plant(now + 1.0), [])
        self.assertIsNone(snd.S["carrier"])
        snd._bot_plant(now + snd.BOTS_LEAVE_BOMB_S + 1.0)
        self.assertEqual(snd.S["carrier"], 0x2003)

    def test_round_one_counts_the_players_own_side(self):
        """Dec 6, a player's report. At round 1's
        start the bots' table still had the player on EDEN (default / the last match), so with an attacking bot
        alive the bomb went to the bot (or, on a map with no plant spots for bots, nowhere)."""
        bots._STATE["bots"][0x2003] = {"hp": 100, "team": 0, "block": None}
        bots._PLAYERS[0x401]["team"] = 1                    # not yet updated
        me = P(0x401)
        me.team = 0                                         # join_match's side: attacking
        out = snd.start_match([me, P(0x403)], now=0.0, map_id=1017)
        self.assertIsNone(snd.S["carrier"])                 # on the ground, not with the bot
        self.assertEqual(len([m for m in out if m[:1] == b"\xb1"]), 1)
        snd.reset()
        with mock.patch.object(snd, "_setting", lambda k, d: False if k == "snd_start_team" else d):
            snd.start_match([me, P(0x403)], now=0.0, map_id=1017)
        self.assertEqual(snd.S["carrier"], 0x2003)          # as before: the bot had it

    def test_setting_off_handed_out(self):
        with mock.patch.object(snd, "_bomb_on_ground", lambda: False):
            out = snd.start_match(self.players, now=0.0)
        self.assertEqual(snd.S["carrier"], 0x401)
        self.assertTrue(any(m[:1] == b"\xb5" for m in out))

if __name__ == "__main__":
    unittest.main()


class MapBombSpots(unittest.TestCase):
    """Every map with official Search and Destroy data has its own round-start
    bomb spot; Rust's came with a player's replays (Oct 26). Before, Rust's
    bomb appeared at Airport's spot."""

    def test_rust_bomb_spot(self):
        import struct
        saved = snd.S.get("map")
        try:
            snd.S["map"] = 1022
            b1 = snd.bomb_drop_msg()
            self.assertEqual(struct.unpack_from("<3h", b1, 19), (1904, 608, 4835))
            self.assertTrue(snd.official_spawns(0, 1) and snd.official_spawns(1, 0))
        finally:
            snd.S["map"] = saved


class BombSiteDesks(unittest.TestCase):
    """Oct 30 (a player): bots clipped through the bomb-site desks: the desks stand only in Search
    and Destroy, so neither the sight grids nor the bots' paths had them."""

    def test_every_site_has_its_desk_beside_the_official_spot(self):
        from sightline_dev import hazards
        for mp, data in snd.SND_MAPS.items():
            for site, spot in (data.get("sites") or {}).items():
                if not spot:
                    continue
                boxes = hazards.desks(mp)
                self.assertEqual(len(boxes), 2, mp)
                self.assertFalse(any(b.inside((spot[0], spot[1] + 50, spot[2])) for b in boxes), (mp, site))
                near = min(boxes, key=lambda b: (b.pos[0] - spot[0]) ** 2 + (b.pos[2] - spot[2]) ** 2)
                self.assertLess(((near.pos[0] - spot[0]) ** 2 + (near.pos[2] - spot[2]) ** 2) ** 0.5, 300, (mp, site))

    def test_a_desk_blocks_sight_and_pushes_a_bot_out(self):
        from sightline_dev import hazards
        box = hazards.desks(1019)[0]
        c = box.world((-12.0, 70.0, -2.0))                      # the desk's middle
        a, b = (c[0] - 400, c[1], c[2] - 30), (c[0] + 400, c[1], c[2] + 30)
        self.assertTrue(any(hazards.blocks(a, b, d) for d in hazards.desks(1019)))
        over = ((c[0] - 400, c[1] + 200, c[2]), (c[0] + 400, c[1] + 200, c[2]))
        self.assertFalse(any(hazards.blocks(*over, d) for d in hazards.desks(1019)))
        out = box.push_out([c[0], c[1] - 70, c[2]])
        self.assertFalse(box.inside((out[0], c[1], out[2])))

    def test_no_bot_path_through_a_desk(self):
        from sightline_dev import hazards
        box = hazards.desks(1019)[0]
        c = box.world((-12.0, 0.0, -2.0))
        w, e = box.world((-12.0, 0.0, -400.0)), box.world((-12.0, 0.0, 400.0))
        n, s_ = box.world((-400.0, 0.0, -2.0)), box.world((400.0, 0.0, -2.0))
        corner = box.world((-400.0, 0.0, 400.0))
        saved = dict(bots._NAV)
        self.addCleanup(lambda: (bots._NAV.clear(), bots._NAV.update(saved)))
        # w - e straight through the desk; w - corner - e around it
        bots._NAV.clear()
        bots._NAV.update(nodes=[list(w), list(e), list(corner), list(n), list(s_)],
                         edges=[[1, 2], [0, 2], [0, 1], [], []])
        self.assertEqual(bots.prune_nav_boxes([box]), 1)
        self.assertNotIn(1, bots._NAV["edges"][0])
        self.assertIn(2, bots._NAV["edges"][0])

    def test_a_bots_plant_messages_are_the_games_own(self):
        """Oct 31 (a player): after a bot's plant the Defense text was out of
        place. The bots sent 58-byte bodies; the game's own are 105."""
        bot = {"id": struct.pack("<I", 0x7701), "team": 1}
        for site in ("a", "b"):
            for prefix, templates in (("check_start_install_dem_", snd.PLANT_START_BODIES),
                                      ("check_finish_install_dem_", snd.PLANT_FINISH_BODIES)):
                p = snd._plant_payload(prefix, site, templates, bot)
                body = p[2 + p[1]:]
                self.assertEqual(len(body), 105)
                self.assertEqual(body[:4], struct.pack("<I", 0x7701))
                self.assertEqual(body[4 + 9:4 + 13], struct.pack("<I", 0x7701))
                self.assertEqual(body[4], 1 if site == "b" else 0)
                self.assertEqual(body[4 + 8], 1 if prefix.startswith("check_finish") else 6)

    def test_a_bot_plants_from_the_official_spot(self):
        from unittest import mock
        bots._STATE["bots"] = {0x2001: {"hp": 100, "team": 0, "block": None, "id": struct.pack("<I", 0x7701)}}
        bots._PLAYERS.clear()
        bots._PLAYERS[0x401] = {"hp": 100, "team": 1, "dead": False}
        bots._STATE["live_at"] = 0.0
        self.addCleanup(snd.reset)
        spot = snd.SND_MAPS["1019"]["sites"]["a"]
        with mock.patch.dict(snd.SND_MAPS, {"1017": dict(snd.SND_MAPS["1019"])}):
            snd.start_match([P(0x401)], now=0.0)
            snd.S["map"] = 1019
            snd.S["bot_site"] = "a"
            from sightline_dev import hazards
            desk = min(hazards.desks(1019), key=lambda b: (b.pos[0] - spot[0]) ** 2 + (b.pos[2] - spot[2]) ** 2)
            # it came round the far side of the desk
            far = desk.world((-12.0, 0.0, -2.0))
            bots._STATE["bots"][0x2001]["pos"] = [2 * far[0] - spot[0], spot[1], 2 * far[2] - spot[2]]
            snd._bot_plant(10.0)
            pos = bots._STATE["bots"][0x2001]["pos"]
            self.assertFalse(desk.inside((pos[0], pos[1] + 50, pos[2])))
            self.assertLess(((pos[0] - spot[0]) ** 2 + (pos[2] - spot[2]) ** 2) ** 0.5, 1.0)
