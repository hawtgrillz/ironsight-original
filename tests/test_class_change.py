# SPDX-License-Identifier: AGPL-3.0-only
"""Class change in a match (ChangeCharacterSlot 92), Oct 23.

The official server answered 92 01 <u32 old entity> <u32 NEW entity> <block>
and the game moved the player to the new entity. Ours sent a serial there and
kept the old id, so the game and the server named the player differently and
pickups (answered for the old id) never worked.
"""

from pathlib import Path
import struct
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sightline_dev.testpaths import REPLAY_17 as _REPLAY_17  # noqa: E402

from ironsight_retail.protocol import Frame  # noqa: E402
from sightline_dev import login_flow, matchstate  # noqa: E402

bots = login_flow.bots
REPLAY = Path(_REPLAY_17)


class FakeSession:
    def __init__(self, launch_id, account_id):
        self.launch_id = launch_id
        self.account_id = account_id
        self.pushed = []
        self.push = self.pushed.append


@unittest.skipUnless(REPLAY.exists(), "needs the recorded replay")
class ClassChange(unittest.TestCase):
    def setUp(self):
        login_flow.REPLAY_PATH = str(REPLAY)
        matchstate.MATCH.players.clear()
        bots._PLAYERS.clear()
        bots._STATE["finished"] = False
        self.handler = login_flow.make_login_handler(None)
        self.a = FakeSession(b"C" * 16, 3)
        login_flow._match_mode[self.a.launch_id] = 1
        list(self.handler(self.a, Frame(0, bytes.fromhex("770000000000000000030000000000"))))
        self.p = matchstate.MATCH.by_launch(self.a.launch_id)

    def tearDown(self):
        # leave no players, picks or loadout choices behind for other tests
        matchstate.MATCH.players.clear()
        bots._PLAYERS.clear()
        for acc in (3, 4, 5):
            login_flow._set_active_loadout(acc, 0)

    def test_new_entity_adopted(self):
        old = self.p.entity
        bots._PLAYERS.setdefault(old, {"hp": 100.0, "team": 1})
        bots._PLAYERS[old]["spawned_at"] = login_flow.time.monotonic() - 2     # the spawn has settled
        out = login_flow.change_character_slot(self.a, b"\x92\x05\x01")
        m01 = next(m for m in out if m[:2] == b"\x92\x01")
        first, second = struct.unpack_from("<II", m01, 2)
        self.assertEqual(first, old)
        self.assertNotEqual(second, old)
        self.assertEqual(self.p.entity, second)          # the server follows the game
        self.assertIn(second, bots._PLAYERS)
        self.assertNotIn(old, bots._PLAYERS)

    def test_a_held_trigger_waits(self):
        """Nov 20, a player: a loadout key while firing left the old
        gun's firing sound playing (class_swap_after_trigger)."""
        saved = login_flow.match_settings
        self.addCleanup(setattr, login_flow, "match_settings", saved)
        login_flow.match_settings = lambda: dict(saved(), class_swap_after_trigger=True)
        old = self.p.entity
        rec = bots._PLAYERS.setdefault(old, {"hp": 100.0, "team": 1})
        rec["spawned_at"] = login_flow.time.monotonic() - 2
        rec["trigger"] = True
        timers = bots._STATE.setdefault("timers", [])
        n = len(timers)
        self.assertEqual(login_flow.change_character_slot(self.a, b"\x92\x05\x01"), [])
        self.assertEqual(self.p.entity, old)                    # not yet
        self.assertEqual(len(timers), n + 1)
        due, check = timers.pop()
        check()                                                 # still firing: checks again
        self.assertEqual(self.p.entity, old)
        due, check = timers.pop()
        rec["trigger"] = False
        self.a.pushed.clear()
        pushed = []
        orig = login_flow._push_tcp
        login_flow._push_tcp = lambda pl, msgs: pushed.extend(msgs)
        try:
            check()                                             # let go: the change goes through
        finally:
            login_flow._push_tcp = orig
        self.assertNotEqual(self.p.entity, old)
        self.assertTrue(any(m[:2] == b"\x92\x00" for m in pushed))

    def test_the_block_keeps_the_players_team(self):
        """Oct 28, two players: a NAF player changing loadout at a spawn
        went over to EDEN on every screen (the block's first byte, the team,
        stayed the recorded block's 1)."""
        for team in (0, 1):
            self.p.team = team
            bots._PLAYERS.setdefault(self.p.entity, {"hp": 100.0})["team"] = team
            bots._PLAYERS[self.p.entity]["spawned_at"] = login_flow.time.monotonic() - 2
            out = login_flow.change_character_slot(self.a, b"\x92\x05\x01")
            m01 = next(m for m in out if m[:2] == b"\x92\x01")
            self.assertEqual(m01[10], team)

    def test_pickup_after_class_change_names_the_new_entity(self):
        old = self.p.entity
        bots._PLAYERS[old]["spawned_at"] = login_flow.time.monotonic() - 2
        login_flow.change_character_slot(self.a, b"\x92\x05\x02")
        new = self.p.entity
        self.assertNotEqual(new, old)
        with bots._STATE["lock"]:
            bots._STATE["object"] = bots._STATE.get("object", 0) + 1
            obj = bots._STATE["object"]
            bots._DROPS[obj] = True
        sent = []
        saved = login_flow._broadcast
        login_flow._broadcast = sent.extend
        try:
            login_flow.pickup(self.a, b"\xb3" + struct.pack("<I", obj))
        finally:
            login_flow._broadcast = saved
        b4 = next(m for m in sent if m[:1] == b"\xb4")
        self.assertEqual(struct.unpack_from("<II", b4, 1), (new, obj))


    def test_class_change_while_dead_waits_for_the_respawn(self):
        old = self.p.entity
        bots._PLAYERS[old].update(dead=True)
        calls, sent = [], []
        respawn = lambda e: (calls.append(e), [])[1]
        bots.arm_respawn(old, bots._player_back(old, sent.extend, respawn))
        bots._PLAYERS[old]["dead_at"] -= 60          # the respawn delay is over
        out = login_flow.change_character_slot(self.a, b"\x92\x05\x02")   # on the death screen
        self.assertEqual(out, [])                      # official: no answer while dead
        self.assertEqual(self.p.entity, old)
        self.assertTrue(bots.request_respawn(old))
        self.assertEqual(calls, [old])

    def test_change_right_after_a_spawn_waits_for_the_spawn_to_settle(self):
        """Nov 3, a player: a loadout key pressed
        as they respawned; the swap's 92 00/01 (8584 -> 8585) went out before
        the respawn's 8d 8584, their game kept 8584 and they froze for everyone.
        Now the swap waits until the spawn has settled, then goes out."""
        old = self.p.entity
        bots._PLAYERS[old]["spawned_at"] = login_flow.time.monotonic()   # just respawned
        with bots._STATE["lock"]:
            bots._STATE["timers"].clear()
        out = login_flow.change_character_slot(self.a, b"\x92\x05\x02")
        self.assertEqual(out, [])
        self.assertEqual(self.p.entity, old)             # nothing yet: the 8d goes first
        with bots._STATE["lock"]:
            timers = list(bots._STATE["timers"])
            bots._STATE["timers"].clear()
        self.assertEqual(len(timers), 1)
        due, fn = timers[0]
        self.assertAlmostEqual(due - bots._PLAYERS[old]["spawned_at"], login_flow.CLASS_SWAP_SETTLE_SECONDS, places=3)
        pushed = []
        saved = login_flow._push_tcp
        login_flow._push_tcp = lambda pl, msgs: pushed.append((pl.launch_id, list(msgs)))
        try:
            fn()
        finally:
            login_flow._push_tcp = saved
        new = self.p.entity
        self.assertNotEqual(new, old)
        own = [msgs for launch, msgs in pushed if launch == self.a.launch_id]
        self.assertEqual([m[:2] for m in own[-1]], [b"\x92\x00", b"\x92\x01", b"\xc3\x03"])
        self.assertEqual(struct.unpack_from("<II", own[-1][1], 2), (old, new))

    def test_a_settling_change_drops_when_another_loadout_was_picked(self):
        bots._PLAYERS[self.p.entity]["spawned_at"] = login_flow.time.monotonic()
        with bots._STATE["lock"]:
            bots._STATE["timers"].clear()
        login_flow.change_character_slot(self.a, b"\x92\x05\x02")
        login_flow.change_character_slot(self.a, b"\x92\x05\x05")
        with bots._STATE["lock"]:
            timers = list(bots._STATE["timers"])
            bots._STATE["timers"].clear()
        pushed = []
        saved = login_flow._push_tcp
        login_flow._push_tcp = lambda pl, msgs: pushed.append((pl.launch_id, list(msgs)))
        try:
            for _due, fn in timers:
                fn()
        finally:
            login_flow._push_tcp = saved
        own = [msgs for launch, msgs in pushed if launch == self.a.launch_id]
        self.assertEqual(len(own), 1)                    # only the last pick is applied
        self.assertEqual(own[0][0][6:8], b"\x05\x05")

    def test_mid_fight_class_change_waits(self):
        old = self.p.entity
        bots._PLAYERS[old]["spawned_at"] -= 30         # spawned 30 s ago
        # the HUD's "loadout 4 after respawn" popup (ReserveChangeCharacterSlot
        # c1 05 <loadout>; Nov 12, a player)
        self.assertEqual(login_flow.change_character_slot(self.a, b"\x92\x05\x03"), [b"\xc1\x05\x03"])
        self.assertEqual(self.p.entity, old)           # no teleport to the spawn
        saved = login_flow._load_json(login_flow.EQUIP_PATH, {}).get("_active", {})
        self.assertEqual(saved.get(str(self.a.account_id)), 3)   # used at the next respawn

    def test_the_player_is_told_its_loadout_first(self):
        """Nov 1 (emotes): the official server answered the player 92 00 <new
        entity> <loadout> <loadout> <block without the team byte>, then 92 01;
        the others got 92 01 only. 92 00 is what fills the game's F5-F7 keys
        with the new loadout's emotes."""
        other = FakeSession(b"D" * 16, 4)
        login_flow._match_mode[other.launch_id] = 1
        list(self.handler(other, Frame(0, bytes.fromhex("770000000000000000030000000000"))))
        other.pushed.clear()
        bots._PLAYERS[self.p.entity]["spawned_at"] = login_flow.time.monotonic() - 2
        pushed = []
        saved = login_flow._push_tcp
        login_flow._push_tcp = lambda pl, msgs: pushed.append((pl.launch_id, list(msgs)))
        try:
            out = login_flow.change_character_slot(self.a, b"\x92\x05\x04")
        finally:
            login_flow._push_tcp = saved
        self.assertEqual([m[:2] for m in out], [b"\x92\x00", b"\x92\x01", b"\xc3\x03"])
        m00, m01, _c3 = out
        new = struct.unpack_from("<I", m01, 6)[0]
        self.assertEqual(struct.unpack_from("<I", m00, 2)[0], new)
        self.assertEqual(m00[6:8], b"\x04\x04")
        self.assertEqual(m00[8:], m01[11:])                 # the same block, no team byte
        to_other = [m for lid, msgs in pushed if lid == other.launch_id for m in msgs]
        self.assertEqual([m[:2] for m in to_other], [b"\x92\x01", b"\xc3\x03"])

    def test_the_new_loadouts_perks_follow(self):
        """Nov 14, a player: perks stopped after a loadout change at
        the start until the next death. Official: ExecuteSkill c3 (u32 player
        id, (u16 1, u16 perk) x3) right after the 92 01, to the player and to
        everyone else (5 of 5 own changes, 79 of 79 others'); ours sent none."""
        other = FakeSession(b"E" * 16, 5)
        login_flow._match_mode[other.launch_id] = 1
        list(self.handler(other, Frame(0, bytes.fromhex("770000000000000000030000000000"))))
        bots._PLAYERS[self.p.entity]["spawned_at"] = login_flow.time.monotonic() - 2
        pushed = []
        saved = login_flow._push_tcp
        login_flow._push_tcp = lambda pl, msgs: pushed.append((pl.launch_id, list(msgs)))
        try:
            out = login_flow.change_character_slot(self.a, b"\x92\x05\x02")
        finally:
            login_flow._push_tcp = saved
        d, _end = login_flow.parse_loadout_block(login_flow.loadout_block(3), 0)
        want = b"\xc3" + struct.pack("<I", 3) + b"".join(
            struct.pack("<HH", 1, r[0]) for r in d["x1"] if r is not None)
        self.assertEqual(out[-1], want)
        to_other = [m for lid, msgs in pushed if lid == other.launch_id for m in msgs]
        self.assertEqual(to_other[-1], want)
        saved_settings = login_flow.match_settings
        login_flow.match_settings = lambda: {"class_change_c3": False}
        try:
            bots._PLAYERS[self.p.entity]["spawned_at"] = login_flow.time.monotonic() - 2
            out = login_flow.change_character_slot(self.a, b"\x92\x05\x03")
        finally:
            login_flow.match_settings = saved_settings
        self.assertNotIn(b"\xc3", [m[:1] for m in out])

    def test_enter_game_names_the_players_loadout(self):
        """Nov 1 (emotes, a player): EnterGame 77 bytes 21 and 22 are the
        player's loadout (official: equal, 0-10); the game fills its F5-F7
        emote keys from loadout byte 22. Ours sent the recording's 3, 3."""
        for lo in (6, 0):
            s = FakeSession(bytes([0x60 + lo]) * 16, 5)
            login_flow._match_mode[s.launch_id] = 1
            out = list(self.handler(s, Frame(0, bytes.fromhex("7700000000000000000300000000%02x" % lo))))
            p77 = next(f.payload if hasattr(f, "payload") else f for f in out
                       if (f.payload if hasattr(f, "payload") else f)[:1] == b"\x77")
            self.assertEqual(p77[21:23], bytes([lo, lo]), f"loadout {lo}")

    def test_moved_away_class_change_waits(self):
        old = self.p.entity
        bots._PLAYERS[old].update(start=[0, 0, 0], pos=[500, 0, 0])
        self.assertEqual(login_flow.change_character_slot(self.a, b"\x92\x05\x01"), [b"\xc1\x05\x01"])
        settings = login_flow.match_settings
        self.addCleanup(setattr, login_flow, "match_settings", settings)
        login_flow.match_settings = lambda: dict(settings(), class_reserve_c1=False)
        self.assertEqual(login_flow.change_character_slot(self.a, b"\x92\x05\x02"), [])

if __name__ == "__main__":
    unittest.main()


class KeptChangeKeepsThisLife(unittest.TestCase):
    """Nov 1 review of ff345dfe: a class change kept for the next respawn
    switched the active loadout at once, so F5-F7's emote fill (and the
    magazine tracking) used the next life's loadout before the respawn."""

    def setUp(self):
        matchstate.MATCH.players.clear()
        bots._PLAYERS.clear()
        self.addCleanup(matchstate.MATCH.players.clear)
        self.addCleanup(bots._PLAYERS.clear)
        self.active = {"lo": 0}
        saved = (login_flow.loadout_block, login_flow._set_active_loadout, login_flow._player_of)
        self.addCleanup(lambda: (setattr(login_flow, "loadout_block", saved[0]),
                                 setattr(login_flow, "_set_active_loadout", saved[1]),
                                 setattr(login_flow, "_player_of", saved[2])))
        login_flow.loadout_block = lambda aid: b"block-%d" % self.active["lo"]
        login_flow._set_active_loadout = lambda aid, lo: self.active.__setitem__("lo", lo)
        self.s = FakeSession(b"K" * 16, 9)
        self.p = matchstate.Player(self.s.launch_id, 9, "k", 0x6a1, 1, self.s)
        login_flow._player_of = lambda session: self.p
        bots.reset_player(self.p.entity)
        bots._PLAYERS[self.p.entity]["spawned_at"] -= 60           # mid-life: the change waits

    def test_this_life_keeps_its_loadout_until_the_respawn(self):
        self.assertEqual(login_flow.change_character_slot(self.s, b"\x92\x05\x03"), [b"\xc1\x05\x03"])
        self.assertEqual(self.active["lo"], 3)                       # the next life's
        self.assertEqual(login_flow.life_loadout_block(self.p), b"block-0")
        login_flow.change_character_slot(self.s, b"\x92\x05\x04")    # a second change: still this life's
        self.assertEqual(login_flow.life_loadout_block(self.p), b"block-0")
        bots.reset_player(self.p.entity)                               # respawned
        self.assertEqual(login_flow.life_loadout_block(self.p), b"block-4")

    def test_without_a_kept_change_it_is_the_active_one(self):
        self.assertEqual(login_flow.life_loadout_block(self.p), b"block-0")
