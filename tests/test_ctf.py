# SPDX-License-Identifier: AGPL-3.0-only
"""Capture the Flag: flag messages against the replays, take / drop / return / capture."""

import math
from pathlib import Path
import struct
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sightline_dev.testpaths import REPLAY_17 as _REPLAY_17  # noqa: E402

from sightline_dev import login_flow, matchstate  # noqa: E402

ctf = login_flow.ctf
bots = login_flow.bots

# 64.rep (Mart)
HOME_EDEN = bytes.fromhex("b100d400ffff00000000000000000035050000daf82c0156f50000ff1f0000ff7f0000ff7f"
                          "000000000000000000000000000002000000ffffffff000000000000")
HOME_NAF = bytes.fromhex("b100d300ffff000000000000000000bf0500002f03a000e20e000000000000ff7f0000ff7f"
                         "000000000000000000000000000002000000ffffffff000000000000")
DROP_EDEN = bytes.fromhex("b100d400ffff0000000000000000002f06000031f9f7008cf50000ff1f0000ff7f0000ff7f"
                          "ae0500000000000000000000000002000000ffffffff000000000000")
GIVE = bytes.fromhex("b5040400000ad400ffff00000000000000000000000100")
TAKEN_NAF = bytes.fromhex("9813666c61675f74616b656e5f6e61665f73656e64000000000060004b413603810600000000"
                          "00000000000000000000000000000000000000000100000000")
TEAM_SCORE = bytes.fromhex("3e400026000100000000000000000000000000000000000000")


class P:
    def __init__(self, ent):
        self.entity = ent


def hold_ctf_pump(case):
    """The server's background round thread (ctf_pump) resets a CTF match
    with no players; hold its lock so it can't run mid-test (a flag
    reward went missing once in a full run)."""
    login_flow._ctf_lock.acquire()
    case.addCleanup(login_flow._ctf_lock.release)


class Flags(unittest.TestCase):
    def setUp(self):
        hold_ctf_pump(self)
        bots._PLAYERS.clear()
        bots._STATE["object"] = 1000
        self.out = ctf.start_match(1006)

    def tearDown(self):
        ctf.reset()

    def test_bytes(self):
        self.assertEqual(ctf.flag_msg(1, 1333, [-1830, 300, -2730]), HOME_EDEN)
        self.assertEqual(ctf.flag_msg(0, 1471, [815, 160, 3810]), HOME_NAF)
        self.assertEqual(ctf.flag_msg(1, 1583, [-1743, 247, -2676], 1454), DROP_EDEN)
        self.assertEqual(ctf.give_msg(0x404, 1), GIVE)
        self.assertEqual(ctf.trigger_msg("flag_taken_naf_send", "edn_flag"), TAKEN_NAF)
        ctf.S["score"] = {0: 1, 1: 0}
        self.assertEqual(ctf.team_score_msg()[5:], TEAM_SCORE[5:])

    def test_start(self):
        """Nov 9: one b1 with both flags, EDEN's first, each with the
        opening byte set, as in every official CTF opening (24.rep, 35.rep:
        b100d400ffff... 129 bytes)."""
        self.assertEqual(len(self.out), 1)
        b1 = self.out[0]
        self.assertEqual((b1[0], len(b1)), (0xB1, 129))
        self.assertEqual(struct.unpack_from("<H", b1, 2)[0], 212)
        self.assertEqual(struct.unpack_from("<H", b1, 66)[0], 211)
        self.assertEqual(struct.unpack_from("<3h", b1, 19), (-1830, 300, -2730))
        self.assertEqual(struct.unpack_from("<3h", b1, 19 + 64), (815, 160, 3810))
        self.assertEqual((b1[59], b1[59 + 64]), (1, 1))
        self.assertLess(struct.unpack_from("<I", b1, 15)[0], struct.unpack_from("<I", b1, 15 + 64)[0])
        # everything but the opening byte as a single flag message
        self.assertEqual(b1[:59] + b"\x00" + b1[60:65],
                         ctf.flag_msg(1, ctf.S["flags"][1]["obj"], ctf.S["flags"][1]["pos"]))

    def test_join_state_batches_the_lying_flags(self):
        out = ctf.join_state()
        self.assertEqual([m[0] for m in out], [0xB1, 0x3E])
        self.assertEqual(len(out[0]), 129)
        self.assertEqual((out[0][59], out[0][123]), (1, 1))

    def test_events_keep_the_byte_off(self):
        # a return, a capture or a drop: single b1s with 0, as official (1,668 of 1,700)
        self.assertEqual(ctf._to_home(0)[59], 0)
        self.assertEqual(ctf.flag_msg(1, 1583, [-1743, 247, -2676], 1454)[59], 0)

    def test_a_flag_carrier_bot_drops_no_gun(self):
        """Dec 16, a player (Mart CTF, videos 2 and 4): the pick-up bar broke off where the flag lay on the dead
        carrier's gun. A bot that dies carrying a flag drops no gun; one without a flag still does."""
        from unittest import mock
        bot = 0x7f01
        ctf.S["flags"][1].update(state="carried", carrier=bot)
        self.assertTrue(ctf.carries(bot))
        self.assertFalse(ctf.carries(0x7f02))
        saved = {k: bots._STATE.get(k) for k in ("flag_carrier_hook", "weapon_entry_hook", "ctf_carrier_no_gun")}
        self.addCleanup(lambda: [bots._STATE.__setitem__(k, v) for k, v in saved.items()])
        bots._STATE["flag_carrier_hook"] = ctf.carries
        bots._STATE["weapon_entry_hook"] = lambda ent: None
        bots._STATE["ctf_carrier_no_gun"] = True
        with mock.patch.object(bots, "is_bot", return_value=True), \
                mock.patch.object(bots, "_picked_entry", return_value=None) as picked:
            self.assertEqual(bots.weapon_drop(bot, pos=[0, 0, 0]), [])
            picked.assert_not_called()               # it stopped before looking for a gun
            bots.weapon_drop(0x7f02, pos=[0, 0, 0])
            picked.assert_called_once()              # a bot with no flag goes on as before

    def test_a_player_who_dies_with_the_flag(self):
        """Behind "ctf_player_carrier_no_gun" (off): a player's gun doesn't go down onto the flag either."""
        from unittest import mock
        me, gun = 0x401, struct.pack("<HHQ", 5, 112, 0) + b"\x00"
        ctf.S["flags"][1].update(state="carried", carrier=me)
        keys = ("flag_carrier_hook", "weapon_entry_hook", "ctf_player_carrier_no_gun")
        saved = {k: bots._STATE.get(k) for k in keys}
        self.addCleanup(lambda: [bots._STATE.__setitem__(k, v) for k, v in saved.items()])
        bots._STATE["flag_carrier_hook"] = ctf.carries
        bots._STATE["weapon_entry_hook"] = lambda ent: gun
        with mock.patch.object(bots, "is_bot", return_value=False), \
                mock.patch.object(bots, "_picked_entry", return_value=None):
            bots._STATE.pop("ctf_player_carrier_no_gun", None)            # a server from before this setting
            self.assertEqual([m[:2] for m in bots.weapon_drop(me, pos=[0, 0, 0])], [b"\xb1\x00"])
            bots._STATE["ctf_player_carrier_no_gun"] = True
            self.assertEqual(bots.weapon_drop(me, pos=[0, 0, 0]), [])
            self.assertEqual(len(bots.weapon_drop(0x402, pos=[0, 0, 0])), 1)      # no flag: their gun as ever

    def test_a_dead_bots_flag_settles_beside_its_body(self):
        """Dec 16, a player + a player: the bar kept restarting where the flag lay in the dead carrier's
        body. It settles FLAG_BESIDE_CM away where the floor is level and the line is clear; else where it fell."""
        class Grid:
            def __init__(self, wall_x=None):
                self.wall_x = wall_x
            def floor_below(self, x, y, z, depth):
                return 0.0 if y >= 0.0 >= y - depth else None
            def clear(self, a, b, sa=0, sb=0):
                return self.wall_x is None or not (min(a[0], b[0]) < self.wall_x < max(a[0], b[0])) and b[0] < self.wall_x
        saved = bots._STATE.get("bots", {}).get(0x7e01)
        bots._STATE.setdefault("bots", {})[0x7e01] = {"yaw": 0}
        self.addCleanup(lambda: bots._STATE["bots"].pop(0x7e01, None))
        x, z = ctf._beside_body(Grid(), 100.0, 10.0, 200.0, 0x7e01)
        self.assertAlmostEqual(math.hypot(x - 100.0, z - 200.0), ctf.FLAG_BESIDE_CM, delta=0.01)
        self.assertLess(z, 200.0)                       # behind a bot facing +z
        class NoFloor(Grid):
            def floor_below(self, x, y, z, depth):
                return 0.0 if (x, z) == (100.0, 200.0) else None
        self.assertEqual(ctf._beside_body(NoFloor(), 100.0, 10.0, 200.0, 0x7e01), (100.0, 200.0))
        from unittest import mock
        with mock.patch.object(login_flow, "match_settings", return_value={"ctf_flag_beside_body": False}):
            self.assertEqual(ctf._beside_body(Grid(), 100.0, 10.0, 200.0, 0x7e01), (100.0, 200.0))

    def test_take_drop_return_capture(self):
        naf, eden = 0x401, 0x411
        bots._PLAYERS[naf] = {"team": 0, "dead": False, "pos": [0, 0, 0]}
        bots._PLAYERS[eden] = {"team": 1, "dead": False, "pos": [0, 0, 0]}
        eden_flag = ctf.S["flags"][1]["obj"]
        bots._PLAYERS[naf]["pos"] = list(ctf.S["flags"][1]["pos"])
        out = ctf.on_pickup(naf, b"\xb3" + struct.pack("<I", eden_flag))
        self.assertEqual(out[0][:6], b"\xb5" + struct.pack("<IB", naf, 10))
        # (the taker's +50 and ContributionPoint come before the event: official order)
        self.assertIn(b"flag_taken_naf_send", next(m for m in out if m[0] == 0x98))
        self.assertEqual(out[-1], b"\xb4" + struct.pack("<II", naf, eden_flag))
        # the carrier dies: the flag drops where it fell
        bots._PLAYERS[naf]["pos"] = [100, 50, 200]
        out = ctf.on_death(naf, eden)
        self.assertEqual(struct.unpack_from("<3h", out[0], 19), (100, 50, 200))
        self.assertEqual(struct.unpack_from("<I", out[0], 37)[0], naf)
        dropped = ctf.S["flags"][1]["obj"]
        # EDEN touches its dropped flag: back home
        bots._PLAYERS[eden]["pos"] = [100, 50, 200]
        out = ctf.on_pickup(eden, b"\xb3" + struct.pack("<I", dropped))
        self.assertIn(b"trigger_recove_eden_send", next(m for m in out if m[0] == 0x98))
        self.assertEqual(ctf.S["flags"][1]["state"], "home")
        # NAF takes it again and runs to its own goal (its flag is home)
        bots._PLAYERS[naf]["pos"] = list(ctf.S["flags"][1]["pos"])
        ctf.on_pickup(naf, b"\xb3" + struct.pack("<I", ctf.S["flags"][1]["obj"]))
        goal = ctf._obj("t_goal_naf")["pos"]
        bots._PLAYERS[naf]["pos"] = [goal[0], goal[1] - 50, goal[2]]
        out = ctf.tick([P(naf), P(eden)])
        self.assertEqual(ctf.S["score"], {0: 1, 1: 0})
        self.assertEqual(out[1][5:13], struct.pack("<II", 1, 0))
        self.assertIn(b"trigger_goalin_naf_send", out[-1])
        self.assertEqual(ctf.S["flags"][1]["state"], "home")

    def test_a_death_handled_twice_at_once_drops_the_flag_once(self):
        """Nov 6: two threads handled one
        carrier's death together and dropped the flag twice (objects 0x20e3
        and 0x20e4 at one spot); the game showed the first, the server knew
        the second, and nobody could pick it up or return it."""
        import threading
        import time as _t
        naf, eden = 0x401, 0x411
        bots._PLAYERS[naf] = {"team": 0, "dead": False, "pos": list(ctf.S["flags"][1]["pos"])}
        bots._PLAYERS[eden] = {"team": 1, "dead": False, "pos": [0, 0, 0]}
        ctf.on_pickup(naf, b"\xb3" + struct.pack("<I", ctf.S["flags"][1]["obj"]))
        self.assertEqual(ctf.S["flags"][1]["state"], "carried")
        bots._PLAYERS[naf]["pos"] = [100, 50, 200]

        class Slow(dict):                  # widens the gap between the check and the drop
            def get(self, k, d=None):
                _t.sleep(0.05)
                return dict.get(self, k, d)
        saved = bots._PLAYERS
        slow = Slow(saved)
        bots._PLAYERS = slow
        self.addCleanup(setattr, bots, "_PLAYERS", saved)
        outs = []
        threads = [threading.Thread(target=lambda: outs.append(ctf.on_death(naf, eden))) for _ in range(2)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        drops = [m for o in outs for m in o if m[:1] == b"\xb1"]
        self.assertEqual(len(drops), 1)
        bots._PLAYERS = saved
        # and the one dropped can be returned
        bots._PLAYERS[eden]["pos"] = [100, 50, 200]
        obj = struct.unpack_from("<I", drops[0], 15)[0]
        self.assertEqual(obj, ctf.S["flags"][1]["obj"])
        ctf.S.setdefault("dropped_at", {})[1] = -1e9
        out = ctf.on_pickup(eden, b"\xb3" + struct.pack("<I", obj))
        self.assertEqual(ctf.S["flags"][1]["state"], "home")
        self.assertTrue(out)

    def test_a_bot_returns_its_own_dropped_flag(self):
        """Oct 31, a player: bots standing on their own dropped flag didn't
        return it."""
        import time
        naf = 0x401
        bots._PLAYERS[naf] = {"team": 0, "dead": False, "pos": list(ctf.S["flags"][1]["pos"])}
        saved = dict(bots._STATE.get("bots", {}))
        self.addCleanup(lambda: (bots._STATE["bots"].clear(), bots._STATE["bots"].update(saved)))
        bots._STATE["bots"] = {}
        ctf.on_pickup(naf, b"\xb3" + struct.pack("<I", ctf.S["flags"][1]["obj"]))
        bots._PLAYERS[naf]["pos"] = [100, 50, 200]
        ctf.on_death(naf, 0x2A01)
        dropped = ctf.S["flags"][1]["obj"]
        ctf.S.setdefault("dropped_at", {})[1] = time.monotonic() - 5
        bots._STATE["bots"][0x2A05] = {"team": 0, "hp": 100, "pos": [120, 50, 210], "id": 0x7A05}      # NAF bot: not its flag
        self.assertEqual(ctf._bot_returns(), [])
        bots._STATE["bots"][0x2A06] = {"team": 1, "hp": 100, "pos": [600, 50, 200], "id": 0x7A06}      # EDEN, too far
        self.assertEqual(ctf._bot_returns(), [])
        bots._STATE["bots"][0x2A06]["pos"] = [150, 60, 230]
        t0 = time.monotonic()
        self.assertEqual(ctf._bot_returns(now=t0), [])                  # it has to stay a moment
        self.assertEqual(ctf._bot_returns(now=t0 + 1.0), [])
        out = ctf._bot_returns(now=t0 + ctf.RETURN_HOLD_SECONDS)
        self.assertEqual(ctf.S["flags"][1]["state"], "home")
        self.assertTrue(any(b"trigger_recove_eden_send" in m for m in out))
        self.assertIn(b"\xb4" + struct.pack("<II", 0x2A06, dropped), out)
        self.assertFalse(any(m[:1] == b"\xb5" for m in out))          # nothing put in the bot's hands
        self.assertEqual(ctf._bot_returns(), [])

    def test_a_bot_leaves_the_return_to_a_player_on_the_flag(self):
        """Dec 16, a player: the player's return bar cut out before it filled: a bot of their team returned it first."""
        import time
        naf = 0x401
        bots._PLAYERS[naf] = {"team": 0, "dead": False, "pos": list(ctf.S["flags"][1]["pos"])}
        saved = dict(bots._STATE.get("bots", {}))
        self.addCleanup(lambda: (bots._STATE["bots"].clear(), bots._STATE["bots"].update(saved)))
        bots._STATE["bots"] = {}
        ctf.on_pickup(naf, b"\xb3" + struct.pack("<I", ctf.S["flags"][1]["obj"]))
        bots._PLAYERS[naf]["pos"] = [100, 50, 200]
        ctf.on_death(naf, 0x2A01)
        ctf.S.setdefault("dropped_at", {})[1] = time.monotonic() - 5
        bots._STATE["bots"][0x2A06] = {"team": 1, "hp": 100, "pos": [150, 60, 230], "id": 0x7A06}
        eden = 0x402
        bots._PLAYERS[eden] = {"team": 1, "dead": False, "pos": [110, 50, 190]}
        self.addCleanup(bots._PLAYERS.pop, eden, None)
        with mock.patch.object(ctf, "_team_of", lambda e: 1 if e in (eden, 0x2A06) else 0):
            t0 = time.monotonic()
            ctf._bot_returns(now=t0)
            self.assertEqual(ctf._bot_returns(now=t0 + 5.0), [])        # their bar, not the bot's
            self.assertEqual(ctf.S["flags"][1]["state"], "dropped")
            bots._PLAYERS[eden]["dead"] = True                           # they're gone: the bot may
            ctf._bot_returns(now=t0 + 6.0)
            ctf._bot_returns(now=t0 + 6.0 + ctf.RETURN_HOLD_SECONDS)
            self.assertEqual(ctf.S["flags"][1]["state"], "home")

    def test_a_bot_must_stay_at_the_flag_for_the_return(self):
        """Nov 8, a player: a bot returned its flag the instant it touched it;
        official returns took ~2 s at the flag (a progress bar), takes none."""
        import time
        naf = 0x401
        bots._PLAYERS[naf] = {"team": 0, "dead": False, "pos": list(ctf.S["flags"][1]["pos"])}
        saved = dict(bots._STATE.get("bots", {}))
        self.addCleanup(lambda: (bots._STATE["bots"].clear(), bots._STATE["bots"].update(saved)))
        bots._STATE["bots"] = {}
        ctf.on_pickup(naf, b"\xb3" + struct.pack("<I", ctf.S["flags"][1]["obj"]))
        bots._PLAYERS[naf]["pos"] = [100, 50, 200]
        ctf.on_death(naf, 0x2A01)
        ctf.S.setdefault("dropped_at", {})[1] = time.monotonic() - 5
        bots._STATE["bots"][0x2A07] = {"team": 1, "hp": 100, "pos": [110, 50, 200], "id": 0x7A07}
        t0 = time.monotonic()
        self.assertEqual(ctf._bot_returns(now=t0), [])
        bots._STATE["bots"][0x2A07]["pos"] = [900, 50, 200]                 # walked off: starts again
        self.assertEqual(ctf._bot_returns(now=t0 + 1.5), [])
        bots._STATE["bots"][0x2A07]["pos"] = [110, 50, 200]
        self.assertEqual(ctf._bot_returns(now=t0 + 2.5), [])
        self.assertEqual(ctf._bot_returns(now=t0 + 4.0), [])
        self.assertEqual(ctf.S["flags"][1]["state"], "dropped")
        self.assertTrue(ctf._bot_returns(now=t0 + 4.6))
        self.assertEqual(ctf.S["flags"][1]["state"], "home")

    def test_a_returning_bot_stands_still(self):
        """Nov 10, a player's report"""
        import time
        naf = 0x401
        bots._PLAYERS[naf] = {"team": 0, "dead": False, "pos": list(ctf.S["flags"][1]["pos"])}
        saved = dict(bots._STATE.get("bots", {}))
        self.addCleanup(lambda: (bots._STATE["bots"].clear(), bots._STATE["bots"].update(saved)))
        bots._STATE["bots"] = {}
        ctf.on_pickup(naf, b"\xb3" + struct.pack("<I", ctf.S["flags"][1]["obj"]))
        bots._PLAYERS[naf]["pos"] = [100, 50, 200]
        ctf.on_death(naf, 0x2A01)
        ctf.S.setdefault("dropped_at", {})[1] = time.monotonic() - 5
        bot = {"team": 1, "hp": 100, "pos": [110, 50, 200], "id": 0x7A08, "path": [3, 4, 5]}
        bots._STATE["bots"][0x2A08] = bot
        t0 = time.monotonic()
        self.assertEqual(ctf._bot_returns(now=t0), [])
        self.assertEqual(bot["path"], [])
        self.assertGreater(bot["hold_until"], t0)
        self.assertEqual(ctf._bot_returns(now=t0 + 1.0), [])
        self.assertGreater(bot["hold_until"], t0 + 1.0)
        self.assertTrue(ctf._bot_returns(now=t0 + ctf.RETURN_HOLD_SECONDS))
        self.assertLess(bot["hold_until"], t0 + ctf.RETURN_HOLD_SECONDS + 0.01)   # free once it is back

    def test_the_drop_key_puts_the_flag_down(self):
        """Oct 26: DropItem df 0a 08 edn_flag from the carrier of EDEN's flag."""
        import time
        naf = 0x401
        bots._PLAYERS[naf] = {"team": 0, "dead": False, "pos": list(ctf.S["flags"][1]["pos"])}
        ctf.on_pickup(naf, b"\xb3" + struct.pack("<I", ctf.S["flags"][1]["obj"]))
        bots._PLAYERS[naf]["pos"] = [10, 20, 30]
        self.assertEqual(ctf.on_drop(naf, 11), [])             # not the slot it is in
        out = ctf.on_drop(naf, 10)
        self.assertEqual(struct.unpack_from("<3h", out[0], 19), (10, 20, 30))
        self.assertEqual(struct.unpack_from("<I", out[0], 37)[0], naf)
        self.assertEqual(ctf.S["flags"][1]["state"], "dropped")
        b3 = b"\xb3" + struct.pack("<I", ctf.S["flags"][1]["obj"])
        self.assertEqual(ctf.on_pickup(naf, b3), [])            # straight back: no
        ctf.S["dropped_at"][1] = time.monotonic() - 1.1
        self.assertTrue(ctf.on_pickup(naf, b3))

    def test_no_capture_without_own_flag(self):
        naf, eden = 0x401, 0x411
        bots._PLAYERS[naf] = {"team": 0, "dead": False, "pos": [0, 0, 0]}
        bots._PLAYERS[eden] = {"team": 1, "dead": False, "pos": [0, 0, 0]}
        bots._PLAYERS[naf]["pos"] = list(ctf.S["flags"][1]["pos"])
        bots._PLAYERS[eden]["pos"] = list(ctf.S["flags"][0]["pos"])
        ctf.on_pickup(naf, b"\xb3" + struct.pack("<I", ctf.S["flags"][1]["obj"]))
        ctf.on_pickup(eden, b"\xb3" + struct.pack("<I", ctf.S["flags"][0]["obj"]))
        goal = ctf._obj("t_goal_naf")["pos"]
        bots._PLAYERS[naf]["pos"] = list(goal)
        ctf.tick([P(naf), P(eden)])
        self.assertEqual(ctf.S["score"], {0: 0, 1: 0})

    def banners_on(self, on=True, op=0x1F):
        # the match's 1f (HUD events): 51 is FinishGame
        self.addCleanup(setattr, ctf, "BANNER_OP", ctf.BANNER_OP)
        ctf.BANNER_OP = op
        saved = login_flow.match_settings
        login_flow.match_settings = lambda: {"ctf_banners": on}
        self.addCleanup(setattr, login_flow, "match_settings", saved)
        saved_pids = dict(bots._PIDS)
        self.addCleanup(lambda: (bots._PIDS.clear(), bots._PIDS.update(saved_pids)))
        bots._PIDS.update({0x401: 0x6AEED, 0x411: 0x2E012B})

    def capture_out(self, naf, eden):
        bots._PLAYERS[naf] = {"team": 0, "dead": False, "pos": list(ctf.S["flags"][1]["pos"])}
        bots._PLAYERS[eden] = {"team": 1, "dead": False, "pos": [0, 0, 0]}
        ctf.on_pickup(naf, b"\xb3" + struct.pack("<I", ctf.S["flags"][1]["obj"]))
        goal = ctf._obj("t_goal_naf")["pos"]
        bots._PLAYERS[naf]["pos"] = [goal[0], goal[1] - 50, goal[2]]
        return ctf.tick([P(naf), P(eden)])

    def test_the_capturer_gets_the_flag_captured_banner(self):
        """Nov 8, a player's official clip: "Flag captured!" under the carrier's
        name. 51, u16 10049, u32 banner 57, u32 the capturer's player id, to
        the capturer alone, after their reward and before the goal-in event."""
        self.banners_on()
        out = self.capture_out(0x401, 0x411)
        want = bytes.fromhex("1f4127") + struct.pack("<II", 57, 0x6AEED)
        hits = [m for m in out if bytes(m) == want]
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0].only_for, 0x401)
        k = out.index(hits[0])
        self.assertIn(b"trigger_goalin_naf_send", out[k + 1])
        self.assertTrue(any(m[:1] == b"\xcd" for m in out[:k]))       # the +200 first

    def test_no_banner_with_the_setting_off_or_for_a_bot(self):
        self.banners_on(False)
        self.assertFalse([m for m in self.capture_out(0x401, 0x411) if m[:3] == b"\x1f\x41\x27"])
        ctf.reset()
        ctf.start_match(1006)
        login_flow.match_settings = lambda: {"ctf_banners": True}
        bots._PLAYERS.clear()
        self.assertEqual(ctf._banner(0x7101, ctf.BANNER_CAPTURE), [])      # not a player

    def test_the_banner_op_is_the_matchs_1f(self):
        """Nov 8: the match's message switch sends 1f to the HUD
        event handler (u16 10049, u32 banner, u32 player id); 51 is
        FinishGame."""
        self.assertEqual(ctf.BANNER_OP, 0x1F)
        self.assertEqual(ctf.banner_msg(57, 0x6AEED), b"\x1f\x41\x27" + struct.pack("<II", 57, 0x6AEED))
        self.assertEqual(len(ctf.banner_msg(57, 1)), 11)

    def test_never_as_finish_game(self):
        """Nov 8, a player: a banner sent as 51 is FinishGame on the
        wire; their capture ended the match with Victory at 1 - 0. With no
        tested op (or 51) nothing goes out, whatever the setting says."""
        for op in (None, 0x51):
            self.banners_on(True, op)
            out = self.capture_out(0x401, 0x411)
            self.assertFalse([m for m in out if m[:1] == b"\x51"], op)
            self.assertEqual(ctf._banner(0x401, ctf.BANNER_CAPTURE), [])
            ctf.reset()
            ctf.start_match(1006)

    def test_the_returner_and_the_carrier_killer_get_theirs(self):
        self.banners_on()
        naf, eden = 0x401, 0x411
        sent = []
        self.addCleanup(bots._STATE.__setitem__, "capture_reward_hook", bots._STATE.get("capture_reward_hook"))
        bots._STATE["capture_reward_hook"] = lambda ent, msg: sent.append((ent, msg))
        bots._PLAYERS[naf] = {"team": 0, "dead": False, "pos": list(ctf.S["flags"][1]["pos"])}
        bots._PLAYERS[eden] = {"team": 1, "dead": False, "pos": [0, 0, 0]}
        ctf.on_pickup(naf, b"\xb3" + struct.pack("<I", ctf.S["flags"][1]["obj"]))
        bots._PLAYERS[naf]["pos"] = [100, 50, 200]
        ctf.on_death(naf, eden)
        self.assertEqual(sent[0], (eden, ctf.banner_msg(55, 0x2E012B)))      # then the +50
        self.assertEqual(sent[1][1][:1], b"\xcd")
        bots._PLAYERS[eden]["pos"] = [100, 50, 200]
        out = ctf.on_pickup(eden, b"\xb3" + struct.pack("<I", ctf.S["flags"][1]["obj"]))
        mine = [m for m in out if m[:3] == b"\x1f\x41\x27"]
        self.assertEqual(mine, [ctf.banner_msg(56, 0x2E012B)])
        self.assertEqual(mine[0].only_for, eden)

    def test_pickup_from_far_away_is_refused(self):
        naf = 0x401
        flag = ctf.S["flags"][1]
        far = [flag["pos"][0] + 3000, flag["pos"][1], flag["pos"][2]]
        bots._PLAYERS[naf] = {"team": 0, "dead": False, "pos": far}
        self.assertEqual(ctf.on_pickup(naf, b"\xb3" + struct.pack("<I", flag["obj"])), [])
        self.assertEqual(flag["state"], "home")
        bots._PLAYERS[naf]["pos"] = [flag["pos"][0] + 150, flag["pos"][1], flag["pos"][2]]
        self.assertTrue(ctf.on_pickup(naf, b"\xb3" + struct.pack("<I", flag["obj"])))
        self.assertEqual(flag["state"], "carried")

    def test_spawns(self):
        sp = ctf.team_spawns(1006)
        self.assertTrue(sp[0] and sp[1])
        # (Dec 17) Paloo has its own recorded CTF respawns now (ctf_maps.json); the Team Deathmatch split is checked
        # on it with them left out, as it was before
        self.assertEqual(ctf.team_spawns(1027, [[3500, 0, 2700]]), {0: ctf.CTF_MAPS["1027"]["spawns"]["0"],
                                                                    1: ctf.CTF_MAPS["1027"]["spawns"]["1"]})
        bare = {k: v for k, v in ctf.CTF_MAPS["1027"].items() if k != "spawns"}
        with mock.patch.dict(ctf.CTF_MAPS, {"1027": bare}):
            pal = ctf.team_spawns(1027, [[3500, 0, 2700], [-2700, 0, -2600], [3000, 0, 2000]])
        self.assertEqual(len(pal[0]), 2)

    def test_paloo_sides_leave_the_midfield_corner_out(self):
        """Nov 14, a player (Paloo CTF): respawns at (-2594, -250, 3892), 62 m
        from their flag and 65 m from the enemy's."""
        sp = login_flow._map_spawns(1027, 53)
        corner = (-2594, 3892)
        for key in ("team_a", "team_b"):
            self.assertGreaterEqual(len(sp[key]), ctf.MIN_SIDE_POINTS)
            self.assertFalse([p for p in sp[key] if abs(p[0] - corner[0]) < 5 and abs(p[2] - corner[1]) < 5])
        # a map with its own recorded CTF spawns keeps them as they are
        self.assertEqual(ctf.team_spawns(1006), {0: ctf.CTF_MAPS["1006"]["spawns"]["0"],
                                                 1: ctf.CTF_MAPS["1006"]["spawns"]["1"]})


REPLAY = Path(_REPLAY_17)


@unittest.skipUnless(REPLAY.exists(), "needs the recorded replay")
class CtfMatch(unittest.TestCase):
    def setUp(self):
        from ironsight_retail.protocol import Frame
        login_flow.REPLAY_PATH = str(REPLAY)
        matchstate.MATCH.players.clear()
        bots._PLAYERS.clear()

        class S:
            def __init__(self, lid, acc):
                self.launch_id, self.account_id, self.pushed = lid, acc, []
                self.push = self.pushed.append
        self.s = S(b"F" * 16, 5)
        login_flow._match_mode[self.s.launch_id] = 53
        login_flow._last_quick_mode = 53
        login_flow.set_map(1006)
        h = login_flow.make_login_handler(None)
        list(h(self.s, Frame(0, bytes.fromhex("770000000000000000010000000000"))))
        self.p = matchstate.MATCH.by_launch(self.s.launch_id)

    def tearDown(self):
        ctf.reset()
        login_flow._round_started.discard(self.s.launch_id)

    def test_start_and_drop_on_death(self):
        rs = login_flow.round_start(self.s)
        flags = [m for m in rs if m[0] == 0xB1 and m[2] in (0xD3, 0xD4)]
        self.assertEqual([len(m) for m in flags], [129])      # both in one, as official
        self.assertTrue(bots.DROPS)          # Ammo Supply kills drop magazines in CTF too (a player, Nov 6)
        ent = self.p.entity
        bots._PLAYERS[ent].update(team=1, pos=list(ctf.S["flags"][0]["pos"]))
        obj = ctf.S["flags"][0]["obj"]
        ctf.on_pickup(ent, b"\xb3" + struct.pack("<I", obj))
        bots._PLAYERS[ent]["pos"] = [10, 20, 30]          # runs off with it
        msgs = bots.kill_msgs(ent, 0x2001, 1)
        drop = [m for m in msgs if m[:4] == bytes.fromhex("b100d300")]
        self.assertEqual(len(drop), 1)
        self.assertEqual(struct.unpack_from("<3h", drop[0], 19), (10, 20, 30))

    def test_vote(self):
        seen = set()
        for _ in range(60):
            seen.update(login_flow.vote_maps(53))
        self.assertEqual(seen, {1006, 1020, 1024, 1027, 1028})       # (Titan: in a room only, as the game's own lists)

    def test_titan_from_its_level_file(self):
        """The game's room menu offers Capture the Flag there and Start was refused (Dec 23): the level has the flags, the
        goals and five respawn points a side, as Mart, Cruise and Station."""
        self.assertTrue(login_flow.map_fits_mode(53, 1001))
        m = ctf.CTF_MAPS["1001"]
        for flag, goal in (("naf_flag", "t_goal_naf"), ("edn_flag", "t_goal_ede")):
            a, b = m["objects"][flag]["pos"], m["objects"][goal]["pos"]
            self.assertEqual((a[0], a[2]), (b[0], b[2]))                # each flag inside its own goal
        home = {t: m["objects"][f]["pos"] for t, f in ((0, "naf_flag"), (1, "edn_flag"))}
        sp = ctf.team_spawns(1001)
        for t in (0, 1):
            self.assertGreaterEqual(len(sp[t]), 6)
            for p in sp[t]:
                own, other = (((p[0] - home[k][0]) ** 2 + (p[2] - home[k][2]) ** 2) ** .5 for k in (t, 1 - t))
                self.assertLess(own, 0.75 * other, p)
        self.assertTrue(login_flow.tdm_map_reset(1001, 53))


if __name__ == "__main__":
    unittest.main()


class GasStationRespawns(unittest.TestCase):
    """Nov 7, a player's 19.rep: on Gas Station every CTF respawn came back to
    the team's base, a 4 m cluster (the official replays' points), so one
    player at the enemy base caught every respawn. A team whose points are
    one cluster now also respawns on its own side's Team Deathmatch points."""

    def test_gas_station_teams_respawn_on_their_side(self):
        from sightline_dev import bots as b
        sp = login_flow._map_spawns(1028, 53)
        self.assertLess(ctf._spread(sp["team_a"]), ctf.CLUSTER_SPREAD)      # starts: the bases
        self.assertLess(ctf._spread(sp["team_b"]), ctf.CLUSTER_SPREAD)
        for team, key, flag in ((1, "re_a", "edn_flag"), (0, "re_b", "naf_flag")):
            pts = b.respawn_points(sp, team)
            self.assertIs(pts, sp[key])
            self.assertGreater(len(pts), 10)
            self.assertGreater(ctf._spread(pts), ctf.CLUSTER_SPREAD)
            own = ctf._obj(flag, 1028)["pos"]
            other = ctf._obj("naf_flag" if flag == "edn_flag" else "edn_flag", 1028)["pos"]
            for p in pts:
                if p in sp["team_a"] + sp["team_b"]:
                    continue
                self.assertLess(math.hypot(p[0] - own[0], p[2] - own[2]),
                                math.hypot(p[0] - other[0], p[2] - other[2]))

    def test_maps_with_spread_points_keep_them(self):
        from sightline_dev import bots as b
        for m in (1006, 1020, 1024):
            sp = login_flow._map_spawns(m, 53)
            self.assertNotIn("re_a", sp)
            self.assertIs(b.respawn_points(sp, 1), sp["team_a"])
            self.assertIs(b.respawn_points(sp, 0), sp["team_b"])


class BotObjectives(unittest.TestCase):
    """Nov 9, a player's report"""

    def setUp(self):
        hold_ctf_pump(self)
        bots._PLAYERS.clear()
        bots._STATE["object"] = 1000
        bots._STATE["ctf_objectives"] = True
        # these check where a flag settles in height; beside the body is test_a_dead_bots_flag_settles_beside_its_body
        beside = ctf._beside_body
        self.addCleanup(setattr, ctf, "_beside_body", beside)
        ctf._beside_body = lambda g, x, y, z, owner: (x, z)
        self.addCleanup(bots._STATE.pop, "ctf_objectives", None)
        ctf.start_match(1006)

    def tearDown(self):
        ctf.reset()

    def test_each_side_goes_for_the_enemy_flag_then_its_own(self):
        ctf._bot_objectives()
        obj = bots._STATE["objectives"]
        self.assertEqual(obj[0]["pos"], ctf._home(1))           # NAF's bots: EDEN's flag
        self.assertEqual(obj[1]["pos"], ctf._home(0))
        # EDEN's flag taken by a NAF player: EDEN's bots go after the carrier
        bots._PLAYERS[0x401] = {"team": 0, "pos": [10.0, 20.0, 30.0]}
        ctf.S["flags"][1].update(state="carried", carrier=0x401)
        ctf._bot_objectives()
        self.assertEqual(bots._STATE["objectives"][1]["pos"], [10.0, 20.0, 30.0])
        # dropped: back to it, most routes, right by it
        ctf.S["flags"][1].update(state="dropped", carrier=None, pos=[50.0, 60.0, 70.0])
        ctf._bot_objectives()
        o = bots._STATE["objectives"][1]
        self.assertEqual((o["pos"], o["bias"]), ([50.0, 60.0, 70.0], ctf.FLAG_RETURN_BIAS))
        self.assertEqual(bots._objective_for({"team": 1})[0], [50.0, 60.0, 70.0])

    def _carry(self, on=True):
        real = login_flow.match_settings
        login_flow.match_settings = lambda: dict(real(), ctf_bot_carry=on)
        self.addCleanup(setattr, login_flow, "match_settings", real)
        saved = dict(bots._STATE.get("bots", {}))
        self.addCleanup(lambda: (bots._STATE["bots"].clear(), bots._STATE["bots"].update(saved)))
        bots._STATE["bots"] = {}

    def test_a_bot_leaves_the_enemy_flag_to_a_player_of_its_team_on_it(self):
        """Dec 16, players: the flag went to a bot as the player reached it (the bar cut out)."""
        self._carry()
        eden_home = ctf._home(1)
        bots._STATE["bots"][0x2B01] = {"team": 0, "hp": 100, "pos": [eden_home[0] + 120, eden_home[1], eden_home[2]],
                                       "id": 0x7B01, "path": [1, 2]}
        saved = dict(bots._PLAYERS)
        self.addCleanup(lambda: (bots._PLAYERS.clear(), bots._PLAYERS.update(saved)))
        bots._PLAYERS[0x401] = {"team": 0, "dead": False, "pos": [eden_home[0] + 60, eden_home[1], eden_home[2]]}
        with mock.patch.object(ctf, "_team_of", lambda e: 0 if e in (0x401, 0x2B01) else 1):
            self.assertEqual(ctf._bot_takes(), [])
            self.assertEqual(ctf.S["flags"][1]["state"], "home")
            bots._PLAYERS[0x401]["pos"] = [eden_home[0] + 900, eden_home[1], eden_home[2]]    # they walk off
            ctf._bot_takes()
            self.assertEqual(ctf.S["flags"][1]["carrier"], 0x2B01)

    def test_a_bot_takes_the_enemy_flag_carries_it_home_and_captures(self):
        """Nov 10, a player's report"""
        self._carry()
        eden_home = ctf._home(1)
        naf_bot = {"team": 0, "hp": 100, "pos": [eden_home[0] + 120, eden_home[1], eden_home[2]], "id": 0x7B01,
                   "path": [1, 2]}
        bots._STATE["bots"][0x2B01] = naf_bot
        bots._STATE["bots"][0x2B02] = {"team": 1, "hp": 100, "pos": list(eden_home), "id": 0x7B02}   # EDEN: its own flag
        obj = ctf.S["flags"][1]["obj"]
        out = ctf._bot_takes()
        self.assertEqual(ctf.S["flags"][1]["state"], "carried")
        self.assertEqual(ctf.S["flags"][1]["carrier"], 0x2B01)
        self.assertIn(ctf.give_msg(0x2B01, 1), out)
        self.assertTrue(any(b"flag_taken_naf_send" in m for m in out))
        self.assertIn(b"\xb4" + struct.pack("<II", 0x2B01, obj), out)
        goal = ctf._obj(ctf.GOAL[0])["pos"]
        self.assertEqual(naf_bot["focus"], list(goal))                 # off home
        self.assertTrue(naf_bot["flag_run"])                           # running, not stopping to fight
        self.assertEqual(naf_bot["path"], [])
        self.assertEqual(ctf._bot_takes(), [])                          # carried: nothing more
        naf_bot["pos"] = list(goal)
        out = ctf.tick([])
        self.assertEqual(ctf.scores()[0], 1)
        self.assertEqual(ctf.S["flags"][1]["state"], "home")
        self.assertTrue(any(b"trigger_goalin_naf_send" in m for m in out))
        self.assertNotIn("focus", naf_bot)                              # free again
        self.assertNotIn("flag_run", naf_bot)

    def test_a_carrier_bot_that_dies_drops_it(self):
        self._carry()
        eden_home = ctf._home(1)
        bot = {"team": 0, "hp": 100, "pos": list(eden_home), "id": 0x7B03}
        bots._STATE["bots"][0x2B03] = bot
        ctf._bot_takes()
        bot["pos"] = [eden_home[0] + 900, eden_home[1], eden_home[2]]
        out = ctf.on_death(0x2B03, 0x401)
        self.assertEqual(ctf.S["flags"][1]["state"], "dropped")
        self.assertEqual(ctf.S["flags"][1]["pos"], bot["pos"])
        self.assertTrue(out)
        bot["hp"] = 0                    # (it died; a living one near the flag would go back for it: _bot_roles)
        ctf._bot_objectives()
        self.assertNotIn("focus", bot)

    def test_a_flag_a_bot_dropped_is_laid_down(self):
        """Nov 15, a player's report.
        Official: every dropped flag gets CE entries from the carrier's game
        down to where it rests, upright; a bot has none, so the server sends
        them, on the floor under the bot."""
        self._carry()
        sent = []
        floor = mock.Mock()
        floor.floor_below.return_value = 40.0
        for key, val in (("drop_broadcast", sent.extend), ("sight3d", floor), ("timers", [])):
            self.addCleanup(bots._STATE.__setitem__, key, bots._STATE.get(key))
            bots._STATE[key] = val
        eden_home = ctf._home(1)
        bot = {"team": 0, "hp": 100, "pos": list(eden_home), "id": 0x7B05, "yaw": 0x2345}
        bots._STATE["bots"][0x2B05] = bot
        ctf._bot_takes()
        bot["pos"] = [eden_home[0] + 900, 400.0, eden_home[2]]            # died 3.6 m up a ladder
        out = ctf.on_death(0x2B05, 0x401)
        f = ctf.S["flags"][1]
        self.assertEqual(f["pos"], [eden_home[0] + 900, 40.0, eden_home[2]])   # on the floor
        b1 = next(m for m in out if m[:1] == b"\xb1")
        self.assertEqual(struct.unpack_from("<3h", b1, 19)[1], 40)
        self.assertEqual(len(bots._STATE["timers"]), len(bots.DROP_SETTLE))
        for _due, fn in list(bots._STATE["timers"]):
            fn()
        self.assertEqual(len(sent), len(bots.DROP_SETTLE))
        ce = sent[-1]
        self.assertEqual(ce[:2], b"\xce\x10")
        obj, _stamp, _v, x, y, z, r0, r1, r2 = struct.unpack_from("<IBf3h3H", ce, 2)
        self.assertEqual((obj, y, (r0, r1, r2)), (f["obj"], 40, (0, 0x2345, 0)))
        # taken again before it settled: nothing more for the old drop
        sent.clear()
        bots._STATE["timers"] = []
        bots._STATE["bots"][0x2B06] = {"team": 0, "hp": 100, "pos": list(f["pos"]), "id": 0x7B06}
        ctf.S.get("dropped_at", {}).pop(1, None)          # (death drops have no pickup lock)
        ctf._bot_takes()
        self.assertEqual(f["state"], "carried")

    def _bot_drop_at(self, pos, floor_y, raise_cm):
        self._carry()
        sent = []
        floor = mock.Mock()
        floor.floor_below.return_value = floor_y
        for key, val in (("drop_broadcast", sent.extend), ("sight3d", floor), ("timers", [])):
            self.addCleanup(bots._STATE.__setitem__, key, bots._STATE.get(key))
            bots._STATE[key] = val
        eden_home = ctf._home(1)
        bot = {"team": 0, "hp": 100, "pos": list(eden_home), "id": 0x7B07, "yaw": 0}
        bots._STATE["bots"][0x2B07] = bot
        ctf._bot_takes()
        bot["pos"] = list(pos)
        settings = {"ctf_drop_raise_cm": raise_cm} if raise_cm is not None else {}
        with mock.patch.object(login_flow, "match_settings", return_value=settings):
            out = ctf.on_death(0x2B07, 0x401)
        b1 = next(m for m in out if m[:1] == b"\xb1")
        return ctf.S["flags"][1], struct.unpack_from("<3h", b1, 19)[1], floor

    def test_a_bot_drop_just_under_the_floor_is_raised_with_the_setting(self):
        """Nov 21, a player (Cruise): a bot carrier died with its feet at
        y -19 on a deck at 0; the flag lay under the deck and their game never
        asked for it."""
        f, y, floor = self._bot_drop_at((1273.0, -19.0, 305.0), 0.0, 20)
        self.assertEqual(f["pos"], [1273.0, 0.0, 305.0])
        self.assertEqual(y, 0)
        self.assertEqual(floor.floor_below.call_args[0][1], 1.0)          # looked from 20 cm over its feet

    def test_a_bot_drop_just_under_the_floor_stays_without_the_setting(self):
        f, y, _floor = self._bot_drop_at((1273.0, -19.0, 305.0), 0.0, None)
        self.assertEqual(f["pos"], [1273.0, -19.0, 305.0])               # as before
        self.assertEqual(y, -19)

    def test_a_floor_farther_up_than_the_setting_is_left(self):
        f, _y, _floor = self._bot_drop_at((1273.0, -60.0, 305.0), 0.0, 20)
        self.assertEqual(f["pos"][1], -60.0)                              # 60 cm: another storey, not a step

    def test_a_bot_on_the_floor_one_voxel_under_the_grid_stays(self):
        f, _y, _floor = self._bot_drop_at((1273.0, -12.5, 305.0), 0.0, 20)
        self.assertEqual(f["pos"][1], -12.5)                              # the grid's own slack: no float

    def test_a_drop_up_a_ladder_still_falls_with_the_setting(self):
        f, _y, _floor = self._bot_drop_at((1273.0, 400.0, 305.0), 40.0, 20)
        self.assertEqual(f["pos"][1], 40.0)

    def test_a_players_drop_is_left_to_their_game(self):
        self._carry()
        sent = []
        self.addCleanup(bots._STATE.__setitem__, "drop_broadcast", bots._STATE.get("drop_broadcast"))
        self.addCleanup(bots._STATE.__setitem__, "timers", bots._STATE.get("timers"))
        bots._STATE["drop_broadcast"], bots._STATE["timers"] = sent.extend, []
        bots._PLAYERS[0x401] = {"team": 0, "pos": [10.0, 20.0, 30.0]}
        ctf.S["flags"][1].update(state="carried", carrier=0x401)
        ctf.on_death(0x401, 0)
        self.assertEqual(bots._STATE["timers"], [])
        self.assertEqual(ctf.S["flags"][1]["pos"], [10.0, 20.0, 30.0])

    def test_no_take_with_the_setting_off(self):
        self._carry(on=False)
        bots._STATE["bots"][0x2B04] = {"team": 0, "hp": 100, "pos": list(ctf._home(1)), "id": 0x7B04}
        self.assertEqual(ctf._bot_takes(), [])
        self.assertEqual(ctf.S["flags"][1]["state"], "home")

    def test_reset_and_the_setting(self):
        ctf._bot_objectives()
        ctf.reset()
        self.assertEqual(bots._STATE["objectives"], {})
        ctf.start_match(1006)
        bots._STATE["ctf_objectives"] = False
        ctf._bot_objectives()
        self.assertEqual(bots._STATE["objectives"], {})
