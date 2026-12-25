# SPDX-License-Identifier: AGPL-3.0-only
"""Mission: Demolition's three bombs with what the players' games really send (Dec 24, a player). A game gets its player out of the planting pose only when
cancel_install_final_NN names that player (gage_stop, 0x14037e7d0); ours named nobody."""
import os
import struct
import sys
import types
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.dirname(__file__))

from sightline_dev import bots, login_flow as lf, matchstate, mission  # noqa: E402
import test_mission_full as full  # noqa: E402

SENT = bytes.fromhex("080000000000001b21516461060800000000000000020000000000000000000000000000000100000000")     # check_start as a game sent it


class Game:
    """The planting half of a player's game."""

    def __init__(self, test, account, entity):
        self.test, self.id, self.entity, self.locked = test, account, entity, False
        self.session = types.SimpleNamespace(account_id=account)
        matchstate.MATCH.players[bytes([account]) * 16] = types.SimpleNamespace(
            account_id=account, entity=entity, launch_id=bytes([account]) * 16)

    def send(self, name, state):
        """The game's report of a trigger, and what comes back for it."""
        raw, before = name.encode(), len(self.test.sent)
        body = struct.pack("<I", self.id) + mission.name_key("f_use" + name[-1]) + bytes([6]) + struct.pack(
            "<IIIIiI", self.id, 0, state, 0, 0, 0) + b"\1" + bytes(4)
        took = lf._mission_act(self.session, b"\x98" + bytes([len(raw)]) + raw + body)
        back = self.test.sent[before:]
        self.hear(back)
        return took, back

    def hear(self, msgs):
        for m in msgs:
            if m[:1] == b"\x98" and m[2:2 + m[1]].startswith(b"cancel_install_final_"):
                if struct.unpack_from("<I", m, 2 + m[1])[0] == self.id:
                    self.locked = False

    def hold(self, bomb):
        self.locked = True
        return self.send(f"check_start_install_{bomb}", 2)

    def let_go(self, bomb):
        return self.send(f"check_cancel_install_{bomb}", 11)

    def finish(self, bomb):
        self.locked = False                    # its own install_NN, run by the game itself
        self.send(f"check_finish_install_{bomb}", 3)
        self.send(f"install_{bomb}", 3)


@unittest.skipUnless(mission.DATA, "needs mission_data.json")
class Plant(full.FullMission):
    # (the whole-mission tests of the base run in their own file)
    test_emp_is_won_in_order = test_left_to_the_clock_it_is_lost = None
    test_demolition_is_won_with_its_bombs_in_order = None

    def cancels(self, msgs):
        return [m for m in msgs if m[:1] == b"\x98" and b"cancel_install_final" in m[:30]]

    def play_with(self, players):
        """The mission to its end; each bomb is let go once before it is planted, by another player each time."""
        run = self.start(32)
        games = [Game(self, 8 + i, full.ME + i) for i in range(players)]
        pos, seen, planted = (0.0, -99999.0, 0.0), set(), []
        self.step(pos)
        for i in range(600):
            nxt = full._next_target(run, seen) if i % 3 == 0 else None
            if nxt is not None:
                kind, name, obj = nxt
                seen.add(name)
                pos = tuple(run.boxes[obj].pos)
                if kind == "plant":
                    bomb = name[-2:]
                    g = games[len(planted) % players]
                    self.step(pos)
                    g.hold(bomb)
                    g.let_go(bomb)
                    self.assertFalse(g.locked, bomb)
                    g.hold(bomb)
                    self.step(pos, dt=7.0)
                    g.finish(bomb)
                    planted.append(bomb)
                elif kind == "use":
                    games[0].send(name, 0)
            self.step(pos)
            if run.result is not None:
                break
        self.assertEqual((run.result, planted), ("naf", ["01", "02", "03"]))
        for n in (1, 2, 3):
            self.assertEqual(self.names().count(f"main_f_end{n}"), 1)          # once, though the game reports it twice
        self.assertEqual(run.planting, {})
        human = lf._mission_human_team()
        self.assertTrue(lf._score_reached(32))
        self.assertEqual(lf._team_scores(32), {human: 1, 1 - human: 0})

    def at_the_first_bomb(self):
        run = self.start(32)
        self.step((0.0, -99999.0, 0.0))
        run.set_object("f_use1", True)                      # (the script has come to it)
        run.take()
        return run

    def test_alone(self):
        self.play_with(1)

    def test_with_a_party_of_three(self):
        self.play_with(3)

    def test_his_own_bytes_and_the_answer(self):
        self.at_the_first_bomb()
        g = Game(self, 8, full.ME)
        name = b"check_start_install_01"
        self.assertEqual(struct.pack("<I", 8) + mission.name_key("f_use1") + bytes([6]) + struct.pack(
            "<IIIIiI", 8, 0, 2, 0, 0, 0) + b"\1" + bytes(4), SENT)
        lf._mission_act(g.session, b"\x98" + bytes([len(name)]) + name + SENT)
        self.assertEqual(lf._MISSION["run"].planting, {"01": 8})
        _took, back = g.let_go("01")
        (m,) = self.cancels(back)
        body = m[2 + m[1]:]
        self.assertEqual(struct.unpack_from("<I", body)[0], 8)                    # the planter, as in Search and Destroy
        self.assertEqual(body[4:12], mission.name_key("f_use1"))
        self.assertEqual(struct.unpack_from("<III", body, 13), (0, 0, 0))          # the bomb is free again
        self.assertEqual(lf._MISSION["run"].planting, {})

    def test_leaving_the_spot(self):
        self.at_the_first_bomb()
        g = Game(self, 8, full.ME)
        g.hold("01")
        g.send("leave_install_01", 11)
        self.assertFalse(g.locked)

    def test_somebody_else_cant_free_it(self):
        self.at_the_first_bomb()
        a, b = Game(self, 8, full.ME), Game(self, 9, full.ME + 1)
        a.hold("01")
        _took, back = b.let_go("01")
        self.assertEqual(self.cancels(back), [])
        self.assertEqual(lf._MISSION["run"].planting, {"01": 8})

    def test_a_planter_who_dies_or_leaves_frees_the_bomb(self):
        for how in ("dies", "leaves"):
            with self.subTest(how=how):
                self.at_the_first_bomb()
                pos = (0.0, -99999.0, 0.0)
                g = Game(self, 8, full.ME)
                g.hold("01")
                self.step(pos)
                self.assertEqual(self.cancels(self.sent), [])
                if how == "dies":
                    bots._PLAYERS[full.ME]["dead"] = True
                else:
                    matchstate.MATCH.players.clear()
                self.clock[0] += 0.2
                lf._mission_tick()
                (m,) = self.cancels(self.sent)
                self.assertEqual(struct.unpack_from("<I", m, 2 + m[1])[0], 8)
                self.clock[0] += 0.2
                lf._mission_tick()
                self.assertEqual(len(self.cancels(self.sent)), 1)                 # once
                self.doCleanups()


if __name__ == "__main__":
    unittest.main()
