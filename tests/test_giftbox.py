# SPDX-License-Identifier: AGPL-3.0-only
"""Snowball's gift box (giftbox.py; Nov 12, a player): gamemode_ctb.lua's box (gun 253) at the
map's gift_box object, 10 points a second to whoever holds it, dropped where
the holder dies."""
import os
import struct
import sys
import time
import unittest
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sightline_dev import bots, giftbox, login_flow as lf, matchstate  # noqa: E402

ME, BOT = 0x6A01, 0x6A21
TOWER = 1019


class GiftBox(unittest.TestCase):
    def setUp(self):
        self.sent = []
        self.pushed = []
        self.settings = {"snowball_gift_box": True}
        self.me = SimpleNamespace(launch_id=b"G" * 16, entity=ME, account_id=0x77A1, handle="rv")
        saved_state = {k: bots._STATE.get(k) for k in ("bots", "live_at", "finished")}

        def restore_state():
            for k, v in saved_state.items():
                if v is None:
                    bots._STATE.pop(k, None)
                else:
                    bots._STATE[k] = v
        self.addCleanup(restore_state)
        saved_gb = dict(giftbox.S)
        self.addCleanup(lambda: (giftbox.S.clear(), giftbox.S.update(saved_gb)))
        for p in (mock.patch.object(lf, "match_settings", lambda: self.settings),
                  mock.patch.object(lf, "current_map", lambda: TOWER),
                  mock.patch.object(lf, "_broadcast", self.sent.extend),
                  mock.patch.object(lf, "_push_tcp", lambda pl, msgs: self.pushed.append((pl.entity, list(msgs)))),
                  mock.patch.object(lf, "_log_event", lambda *a, **k: None),
                  mock.patch.object(bots, "contribution", lambda ent: [b"\xad" + struct.pack("<I", ent)]),
                  mock.patch.dict(bots._PLAYERS, {ME: {"pos": [0.0, 84.0, 0.0], "team": 2}}, clear=True),
                  mock.patch.dict(bots._STATS, {}, clear=True),
                  mock.patch.dict(matchstate.MATCH.players, {self.me.launch_id: self.me}, clear=True)):
            p.start()
            self.addCleanup(p.stop)
        bots._STATE["bots"] = {BOT: {"hp": 100.0, "pos": [2000.0, 84.0, 2000.0], "name": "[BOT] Noah",
                                     "team": 2, "id": 0x7F0000A1}}
        bots._STATE["finished"] = False
        bots._STATE["live_at"] = time.monotonic() - 5
        giftbox.reset(lf._giftbox_on(lf.SNOWBALL_MODE), TOWER)
        giftbox.S["item"] = 0           # gun 253's form (the use key), as built first
        for p in (mock.patch.object(bots, "_pid", lambda ent: {ME: 0x77A1, BOT: 0x7F0000A1}.get(ent)),):
            p.start()
            self.addCleanup(p.stop)

    def ground(self):
        return [m for m in self.sent if m[:2] == b"\xb1\x00"
                and struct.unpack_from("<H", m, 2)[0] == giftbox.S["ground"][0]]

    def banners(self):
        return [struct.unpack_from("<HII", m, 1) for m in self.sent if m[:1] == bytes([lf.ctf.BANNER_OP])]

    def test_off_unless_set_and_only_on_its_maps(self):
        self.settings = {}
        self.assertFalse(lf._giftbox_on(lf.SNOWBALL_MODE))
        self.settings = {"snowball_gift_box": True}
        self.assertTrue(lf._giftbox_on(lf.SNOWBALL_MODE))
        self.assertFalse(lf._giftbox_on(2))
        with mock.patch.object(lf, "current_map", lambda: 1006):
            self.assertFalse(lf._giftbox_on(lf.SNOWBALL_MODE))

    def test_out_at_the_start_taken_and_scoring(self):
        lf._giftbox_tick()
        boxes = self.ground()
        self.assertEqual(len(boxes), 1)
        obj = struct.unpack_from("<I", boxes[0], 2 + len(giftbox.entry()))[0]
        self.assertEqual(struct.unpack_from("<3h", boxes[0], 6 + len(giftbox.entry())),
                         tuple(int(round(v)) for v in giftbox.SPOTS[TOWER]))
        self.assertEqual(giftbox.join_msgs(), [giftbox.ground_msg(obj, giftbox.S["pos"])])   # a late joiner sees it
        self.sent.clear()
        session = SimpleNamespace(launch_id=self.me.launch_id, account_id=self.me.account_id)
        with mock.patch.object(lf, "_entity_of", lambda s: ME), mock.patch.object(lf, "_player_of", lambda s: self.me):
            lf.pickup(session, b"\xb3" + struct.pack("<I", obj))
        self.assertIn(giftbox.take_msg(ME, obj), self.sent)
        self.assertIn(giftbox.give_msg(ME), self.sent)
        self.assertEqual(giftbox.S["holder"], ME)
        self.assertEqual(giftbox.join_msgs(), [])
        # carried as the SND bomb is: slot 6, the bomb's form
        give = giftbox.give_msg(ME)
        self.assertEqual(give, b"\xb5" + struct.pack("<IBHH", ME, 6, 253, 0xFFFF) + bytes(11) + b"\x01\x00")
        giftbox.S["tick_at"] = 0.0
        lf._giftbox_tick()
        self.assertEqual(bots._STATS[bots._stat_key(ME)]["score"], 10)
        self.assertIn(b"\xad" + struct.pack("<I", ME), self.sent)
        lf._giftbox_tick()                                    # not again within the second
        self.assertEqual(bots._STATS[bots._stat_key(ME)]["score"], 10)

    def test_dropped_where_the_holder_dies_and_a_bot_walks_over_it(self):
        lf._giftbox_tick()
        with bots._STATE["lock"]:
            lf._giftbox_take(ME, time.monotonic())
        bots._PLAYERS[ME]["pos"] = [500.0, 84.0, 600.0]
        lf._giftbox_tick()
        self.sent.clear()
        bots._PLAYERS[ME]["dead"] = True
        lf._giftbox_tick()
        boxes = self.ground()
        self.assertEqual(len(boxes), 1)
        self.assertEqual(struct.unpack_from("<3h", boxes[0], 6 + len(giftbox.entry())), (500, 89, 600))
        self.assertIsNone(giftbox.S["holder"])
        bots._STATE["bots"][BOT]["pos"] = [520.0, 84.0, 650.0]
        lf._giftbox_tick()
        self.assertEqual(giftbox.S["holder"], BOT)
        self.assertIsNone(giftbox.S["obj"])

    def test_bots_go_for_the_box_then_its_holder(self):
        saved = bots._STATE.get("objective")
        self.addCleanup(bots._STATE.__setitem__, "objective", saved)
        lf._giftbox_tick()
        self.assertEqual(bots._STATE["objective"], list(giftbox.SPOTS[TOWER]))
        with bots._STATE["lock"]:
            lf._giftbox_take(ME, time.monotonic())
        bots._PLAYERS[ME]["pos"] = [100.0, 84.0, 50.0]
        lf._giftbox_tick()
        self.assertEqual(bots._STATE["objective"], [100.0, 84.0, 50.0])

    def test_taken_as_the_bomb_is_and_its_holder_marked(self):
        lf._giftbox_tick()
        obj = giftbox.S["obj"]
        self.sent.clear()
        with bots._STATE["lock"]:
            out = lf._giftbox_take(BOT, time.monotonic())
        # the bomb's order: AddPlayerWeapon b5, then PickupFieldObject b4
        self.assertEqual(out[:2], [giftbox.give_msg(BOT), giftbox.take_msg(BOT, obj)])
        bots._STATE["bots"][BOT]["pos"] = [400.0, 84.0, 0.0]
        giftbox.S["tick_at"] = 0.0
        lf._giftbox_tick()
        # every other player sees the holder on the minimap, as if their own UAV saw them
        self.assertEqual(self.pushed, [(ME, [b"\x9a\x00" + struct.pack("<III", ME, BOT, 1500)])])
        self.pushed.clear()
        self.settings["snowball_gift_box_mark"] = False
        giftbox.S["tick_at"] = 0.0
        lf._giftbox_tick()
        self.assertEqual(self.pushed, [])

    def test_the_trinitium_item_its_banners_and_the_reset(self):
        self.settings["snowball_gift_box_item"] = 7007
        giftbox.S["item"] = lf._giftbox_item()
        self.assertEqual(giftbox.S["item"], 7007)
        lf._giftbox_tick()
        items = [m for m in self.sent if m[:2] == b"\xb1\x06"]
        self.assertEqual(len(items), 1)
        self.assertEqual(struct.unpack_from("<HH", items[0], 2), (7007, 7007))     # the Trinitium's touch pickup
        obj = struct.unpack_from("<I", items[0], 14)[0]
        self.assertEqual(obj, giftbox.S["obj"])
        self.sent.clear()
        session = SimpleNamespace(launch_id=self.me.launch_id, account_id=self.me.account_id)
        with mock.patch.object(lf, "_entity_of", lambda s: ME), mock.patch.object(lf, "_player_of", lambda s: self.me):
            lf.pickup(session, b"\xb3" + struct.pack("<I", obj))
        # "<name> picked up the Trinitium!" for everyone, naming the taker
        self.assertEqual(self.banners(), [(10049, 61, 0x77A1)])
        self.assertEqual(giftbox.S["holder"], ME)
        self.sent.clear()
        with mock.patch.object(lf, "_entity_of", lambda s: ME):
            lf.drop_item(session, b"\xdf\x06\x00")
        self.assertEqual(self.banners(), [(10049, 62, 0x77A1), (10049, 63, 0x77A1)])
        dropped = giftbox.S["obj"]
        # the dropper can't take it straight back
        self.sent.clear()
        with mock.patch.object(lf, "_entity_of", lambda s: ME), mock.patch.object(lf, "_player_of", lambda s: self.me):
            lf.pickup(session, b"\xb3" + struct.pack("<I", dropped))
        self.assertEqual(self.sent, [])
        self.assertIsNone(giftbox.S["holder"])
        # nobody takes it: back at its spot after 10 s
        giftbox.S["dropped_at"] -= giftbox.RESET_S + 0.1
        lf._giftbox_tick()
        self.assertIn(b"\xb8" + struct.pack("<IBI", dropped, 6, 0), self.sent)
        self.assertNotEqual(giftbox.S["obj"], dropped)
        self.assertEqual(giftbox.S["pos"], list(giftbox.SPOTS[TOWER]))
        self.assertIsNone(giftbox.S["dropped_at"])

    def test_the_item_form_can_go_out_lower_than_its_spot(self):
        # Nov 14, a player: a report (the game floats the item);
        # 40 cm lower changed nothing on their screen, so 0 by default
        self.assertEqual(giftbox.SINK_CM, 0.0)
        giftbox.reset(True, TOWER, sink_cm=40)
        giftbox.S["item"] = 7007
        lf._giftbox_tick()
        items = [m for m in self.sent if m[:2] == b"\xb1\x06"]
        x, y, z = giftbox.SPOTS[TOWER]
        self.assertEqual(struct.unpack_from("<3h", items[0], 18), (round(x), round(y - 40), round(z)))
        self.assertEqual(giftbox.S["pos"], [x, y, z])                       # bots and drops: the real spot
        self.assertEqual(giftbox.join_msgs()[0], items[0])
        # the gun form lies where it is
        gun = giftbox.ground_msg(1, (x, y, z), item=0)
        self.assertEqual(struct.unpack_from("<3h", gun, 2 + len(giftbox.entry()) + 4), (round(x), round(y), round(z)))

    def test_on_the_floor_and_taken_by_walking_over_it(self):
        # Nov 14, a player's report: the game's own gift box, gun
        # 253 dropped, lies on the floor; walking over it takes it
        self.settings["snowball_gift_box_item"] = 0
        self.assertEqual(lf._giftbox_item(), 0)
        giftbox.S["item"] = lf._giftbox_item()
        lf._giftbox_tick()
        self.assertEqual(len(self.ground()), 1)
        self.assertIsNone(giftbox.S["holder"])                              # 3 m away: not yet
        x, y, z = giftbox.SPOTS[TOWER]
        bots._PLAYERS[ME]["pos"] = [x + 60.0, y - 5.0, z]
        self.sent.clear()
        lf._giftbox_tick()
        self.assertEqual(giftbox.S["holder"], ME)
        self.assertIn(giftbox.give_msg(ME), self.sent)
        self.assertTrue([m for m in self.sent if m[:1] == b"\xb4"])
        # A player: the Remote Bomb in its Winter Present skin lies there; the
        # holder still carries gun 253 in the bomb's slot
        self.assertEqual(giftbox.S["ground"], (223, 5019))
        self.assertEqual(struct.unpack_from("<HH", giftbox.ground_msg(1, (x, y, z)), 2), (223, 5019))
        self.assertEqual(struct.unpack_from("<BH", giftbox.give_msg(ME), 5), (6, 253))
        # the one who just dropped it doesn't take it straight back
        with bots._STATE["lock"]:
            lf._giftbox_drop(ME, "dropped", pos=[x + 60.0, y - 5.0, z])
        lf._giftbox_tick()
        self.assertIsNone(giftbox.S["holder"])
        giftbox.S["dropped_at"] -= giftbox.DROPPER_LOCK_S + 0.1
        lf._giftbox_tick()
        self.assertEqual(giftbox.S["holder"], ME)
        # the use key only
        with bots._STATE["lock"]:
            lf._giftbox_drop(ME, "dropped", pos=[x + 60.0, y - 5.0, z])
        giftbox.S["dropped_at"] -= giftbox.DROPPER_LOCK_S + 0.1
        self.settings["snowball_gift_box_walk_over"] = False
        lf._giftbox_tick()
        self.assertIsNone(giftbox.S["holder"])
        # the Trinitium (the game's own touch): nothing from the server
        self.settings["snowball_gift_box_walk_over"] = True
        giftbox.S["item"] = 7007
        lf._giftbox_tick()
        self.assertIsNone(giftbox.S["holder"])

    def test_the_trinitium_with_the_bomb_hanging_in_it(self):
        # Nov 14, a player's report
        self.assertEqual(lf._giftbox_item(), 7007)
        self.assertFalse(giftbox.DECO)                  # 18:40: off (the bomb lay on the floor)
        giftbox.reset(True, TOWER, deco=True)
        giftbox.S["item"] = lf._giftbox_item()
        lf._giftbox_tick()
        items = [m for m in self.sent if m[:2] == b"\xb1\x06"]
        decos = [m for m in self.sent if m[:2] == b"\xb1\x00"]
        self.assertEqual(len(items), 1)
        self.assertEqual(len(decos), 1)
        x, y, z = giftbox.SPOTS[TOWER]
        self.assertEqual(struct.unpack_from("<HH", decos[0], 2), (223, 5019))
        self.assertEqual(struct.unpack_from("<3h", decos[0], 2 + len(giftbox.entry()) + 4),
                         (round(x), round(y + giftbox.DECO_HANG_CM), round(z)))
        deco = struct.unpack_from("<I", decos[0], 2 + len(giftbox.entry()))[0]
        self.assertEqual(deco, giftbox.S["deco"])
        self.assertEqual(giftbox.join_msgs(), [items[0], decos[0]])
        # the use key on the hanging bomb takes the box; the bomb goes with it
        self.sent.clear()
        session = SimpleNamespace(launch_id=self.me.launch_id, account_id=self.me.account_id)
        with mock.patch.object(lf, "_entity_of", lambda s: ME), mock.patch.object(lf, "_player_of", lambda s: self.me):
            lf.pickup(session, b"\xb3" + struct.pack("<I", deco))
        self.assertEqual(giftbox.S["holder"], ME)
        self.assertIn(b"\xb8" + struct.pack("<IBI", deco, 0, 0), self.sent)
        self.assertIsNone(giftbox.S["deco"])
        # dropped: the box and a new bomb in it where it fell
        self.sent.clear()
        with bots._STATE["lock"]:
            lf._giftbox_drop(ME, "dropped", pos=[500.0, 84.0, 600.0])
        self.assertEqual(len([m for m in self.sent if m[:2] == b"\xb1\x00"]), 0)   # not broadcast here
        self.assertIsNotNone(giftbox.S["deco"])
        # "snowball_gift_box_deco": false = the Trinitium alone
        giftbox.reset(True, TOWER, deco=False)
        giftbox.S["item"] = 7007
        self.sent.clear()
        lf._giftbox_tick()
        self.assertEqual([m for m in self.sent if m[:2] == b"\xb1\x00"], [])

    def test_banners_off_gives_the_chat_lines(self):
        self.settings["snowball_banners"] = False
        lf._giftbox_tick()
        with bots._STATE["lock"]:
            out = lf._giftbox_take(ME, time.monotonic())
        self.assertFalse([m for m in out if m[:1] == bytes([lf.ctf.BANNER_OP])])
        self.assertEqual(len(out), 3)

    def test_no_kill_drops_and_no_line_when_it_comes_out(self):
        """Nov 15, a player's report"""
        self.assertTrue(giftbox.active())
        self.assertFalse(lf.drops_magazines(BOT))
        lf._giftbox_tick()
        line = lf._server_line("A gift box is out: hold it for 10 points a second!")
        self.assertNotIn(line, self.sent)
        self.settings["snowball_box_lines"] = True
        giftbox.reset(True, TOWER)
        self.sent.clear()
        lf._giftbox_tick()
        self.assertIn(line, self.sent)

    def test_the_drop_key(self):
        lf._giftbox_tick()
        with bots._STATE["lock"]:
            lf._giftbox_take(ME, time.monotonic())
        self.sent.clear()
        session = SimpleNamespace(launch_id=self.me.launch_id, account_id=self.me.account_id)
        with mock.patch.object(lf, "_entity_of", lambda s: ME):
            lf.drop_item(session, b"\xdf\x03\x00")
        self.assertEqual(len(self.ground()), 1)
        self.assertIsNone(giftbox.S["holder"])


if __name__ == "__main__":
    unittest.main()


class Spots(unittest.TestCase):
    """Nov 14 (a player's test round): Tower's spot hung over a gap with no floor below it. Every
    spot must lie on a floor of the map's own geometry (its sight grid) and
    by a bot path point, so players and bots can reach it."""

    NAMES = {1019: "tower", 1024: "station"}

    def test_every_spot_is_on_a_floor_by_a_path_point(self):
        import json
        import math
        from sightline_dev import sight3d
        try:
            import numpy as np
        except ImportError:
            self.skipTest("needs numpy")
        with open(os.path.join(os.path.dirname(__file__), "..", "sightline_dev", "map_nav.json"), encoding="utf-8") as fh:
            nav = json.load(fh)
        for map_id, (x, y, z) in giftbox.SPOTS.items():
            name = self.NAMES[map_id]
            path = os.path.join(sight3d.SIGHT_DIR, name + ".bin")
            if not os.path.exists(path):
                self.skipTest("needs the sight grids")
            g = sight3d.read(path)
            bits = np.unpackbits(np.frombuffer(bytes(g.bits), dtype=np.uint8))[: g.sx * g.sy * g.sz]
            bits = bits.reshape(g.sx, g.sy, g.sz)

            def solid(px, py, pz):
                i, j, k = int((px - g.ox) // g.v), int((py - g.oy) // g.v), int((pz - g.oz) // g.v)
                return 0 <= i < g.sx and 0 <= j < g.sy and 0 <= k < g.sz and bool(bits[i, j, k])
            self.assertTrue(any(solid(x, y - d, z) for d in range(0, 40, 5)), f"{name}: no floor under the box")
            near = min(math.hypot(n[0] - x, n[2] - z) + abs(n[1] - y) for n in nav[name]["nodes"])
            self.assertLess(near, giftbox.REACH_CM, f"{name}: no bot path point by the box")
