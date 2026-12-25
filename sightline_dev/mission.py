# SPDX-License-Identifier: AGPL-3.0-only
"""The single-player Missions (Mission: EMP on Airport, mode 29; Mission:
Demolition on Mart, mode 32), run from the game's own trigger scripts.

There are no official recordings of a Mission, so unlike map_triggers.py
(which replays recorded chains) this module runs the map's .trg itself, from
mission_data.json (tools/mission_data.py): 824 triggers on Airport, 815 on
Mart, ~20 kinds of function.

How the trigger script runs (read from the files and checked against the
official chains recorded on other maps, map_triggers.json):

- A trigger fires only while it is enabled ("enable" in the file, then
  lua_call_set_enable_trigger) and, if active_type is "once", only once
  (until it is enabled again). Its conditions must all give their expected
  answer (return="false" flips it): check_play_time (ms since the trigger
  was enabled: the timers on_wait_*), lua_call_is_enable_trigger,
  lua_call_is_acted_trigger, is_playing_animation (passes while its object is
  NOT moving: the official servers ignored presses of a moving button).
- Its functions run in order. lua_call_active_trigger_checked fires another
  trigger (passing the player on when its second param is the actor);
  lua_call_set_enable_trigger turns a trigger on or off (on restarts its
  timer); set_enable_trigger_object turns a trigger OBJECT on or off (the
  zones: a turned-off zone fires nothing) and sends that object's state (c4);
  lua_call_set_enable_entity(entity, on, owner) shows or hides a map entity,
  carried in the owner object's state; start_animation_* / finish_animation
  stamp the object's state (time, flag) and the handler's <complete>
  triggers fire when the animation ends; finish_game ends the round.
  Captions, outlines, camera shakes, mission info and the like are the
  players' games' own business: they run them when the trigger's event
  arrives.
- Every trigger with send_act_packet that the server runs goes out as an
  ActTrigger event (98 <name> u32 player, the TRIGGER OBJECT's state), sent
  after the trigger's own functions ran (children first, as in the official
  chains: Cruise's main_t_bar1_1f comes after its on_off_ events).
- What sets things off: the mode's countdown() (main_start_misN, t_check1..4
  on), "enter" triggers (the first living player into the zone's box: node
  position, rotation, scale x 1 m), "game" triggers (polled every
  update_time: the timers), F presses ("usekey": login_flow passes the
  ActTrigger input_f_* the player's game sends), animation ends.

The waves (npc_spawn_group.xml): each row is NPCs of one kind at one spawn
point. A row with a group_spawn_trigger (gst_*) starts when a living player
first walks into that zone while it is on; a row without one follows the
last row above it in its group that had one, or the round's start. Its
start_delay_sec counts from then, then one NPC every spawn_delay_sec up to
total_count, at most population alive at once. A group whose rows have all
spawned and died fires its group_final_trigger (Airport group 2:
main_emp_end_01); a group's first row starting fires its group_start_trigger.
Each mission's last group is an empty row on gst_final, the zone the end
chain turns on: walking into it finishes the last group, which wins the
mission. Time running out (300 s) loses it (winning_rule_for_timeout eden).

Checkpoints: the countdown turns on t_check1..4, which no trigger uses (the
game's own code moved the respawn); a player reaching one comes back at the
spawn point check_N beside it from then on (the furthest one reached).

Mart's bombs: the players' games run the planting (its mode script's stay /
usekey_down triggers, the gauge, install_time) and report install_NN;
client_act runs the server triggers those call. A plant given up
(check_cancel_install_NN, leave_install_NN) goes back to everyone as
cancel_install_final_NN with the planter's account id: only the player it names
gets out of the planting pose (the game's gage_stop, 0x14037e7d0).

Not built yet: NPC behaviours (they fight as bots), drops.
"""
from __future__ import annotations

import json
import math
import os
import struct

HERE = os.path.dirname(os.path.abspath(__file__))
PATH = os.path.join(HERE, "mission_data.json")
MODES = (29, 32)
TEAM_NONE = 6
ANIM_S = 3.0                     # an animation's length when nothing better is known
MAX_DEPTH = 64                   # a chain deeper than this is a loop in the script
PLANT_START, PLANT_CANCEL = "check_start_install_", "cancel_install_final_"
PLANT_ENDS = ("check_cancel_install_", "leave_install_", "check_finish_install_", "install_")


def _load():
    try:
        with open(PATH, encoding="utf-8") as fh:
            return json.load(fh).get("missions", {})
    except (OSError, ValueError):
        return {}


DATA = _load()


def name_key(name: str) -> bytes:
    """A map object's 8-byte id (tools/objkeys.py); names over 10 letters get a
    hash-free zero key (no such object in these maps' states)."""
    v = len(name) << 60
    for i, c in enumerate(name.lower()[:10]):
        n = (ord(c) - 97 if "a" <= c <= "z" else 26 + ord(c) - 48 if "0" <= c <= "9" else 36)
        v |= n << (54 - 6 * i)
    return v.to_bytes(8, "little")


def has(mode) -> bool:
    try:
        return str(int(mode)) in DATA
    except (TypeError, ValueError):
        return False


def _yaw(rot) -> float:
    x, y, z = rot
    if abs(abs(x) - 180) < 10 and abs(abs(z) - 180) < 10:
        return 180 - y
    return y


class Box:
    """A trigger zone: the node's box (scale x 1 m, centred), turned by its yaw."""

    def __init__(self, node: dict):
        self.pos = node["pos"]
        a = math.radians(-_yaw(node["rot"]))
        self.c, self.s = math.cos(a), math.sin(a)
        self.half = [abs(v) * 50.0 for v in node["scale"]]

    def inside(self, p) -> bool:
        x, y, z = p[0] - self.pos[0], p[1] - self.pos[1], p[2] - self.pos[2]
        lx, lz = x * self.c - z * self.s, x * self.s + z * self.c
        return abs(lx) <= self.half[0] and abs(y) <= self.half[1] and abs(lz) <= self.half[2]


class Run:
    """One Mission round. Feed it the clock and the players; take its messages
    (out) and spawn requests (spawns)."""

    def __init__(self, mode, now: float, anim_s: float = ANIM_S, data: dict | None = None):
        self.mode = int(mode)
        # data: another script's (map_scripts.py: a PvP map's own trigger script, keyed by map)
        m = data if data is not None else DATA[str(self.mode)]
        self.m = m
        self.T = m["triggers"]
        self.nodes = m["nodes"]
        self.anim_s = anim_s
        self.enabled = {n: bool(t["enable"]) for n, t in self.T.items()}
        self.enabled_at = {n: now for n in self.T}
        self.acted: set = set()
        self.obj_on: dict = {}
        self.ents: dict = {}
        self.anim: dict = {}             # object -> [game time, flag, ends at]
        self.pending: list = []          # (due, trigger, actor)
        self.planting: dict = {}         # bomb "01".."03" -> the account planting it (note_plant)
        self.polled: dict = {}
        self.inside: dict = {}           # zone object -> players inside last tick
        self.out: list = []              # messages for everyone, in order
        self.spawns: list = []           # (row index, npc prop, node, team)
        self.fired_log: list = []
        # obj_clock (map_scripts.py, "map_script_obj_state"): the match clock (ms). Given, an animation's finish
        # also stamps its TRIGGER object's state (the match time now, the flag flipped), as the official servers'
        # events carry it (map_triggers.py: Ironwork's run_ani_press_anima1 names press_ani, not the press, with
        # the time and flag of its last finish; the flag says which way the next run goes). Without it the
        # trigger object's state stays (0, 0), so every run event said "forward".
        self.obj_clock = None
        self.started_at = now
        self.deadline = now + m["lua"]["limit_ms"] / 1000.0
        self.result = None               # "naf" (won) / "eden" (lost)
        self.boxes = {k: Box(v) for k, v in self.nodes.items() if v.get("type") in (8, 26)}
        self.zone_triggers = [n for n, t in self.T.items() if t["type"] == "enter"]
        self.game_triggers = [n for n, t in self.T.items() if t["type"] == "game" and t["stand"] != "client"]
        self.rows = []
        last_gst = {}
        for i, r in enumerate(m["waves"]):
            gst = r.get("gst") or last_gst.get(r["group"])
            if r.get("gst"):
                last_gst[r["group"]] = r["gst"]
            self.rows.append({"i": i, **r, "on": gst, "start_at": None, "spawned": 0, "alive": 0,
                              "next_at": None, "dead": 0})
        self.gst_hit: set = set()
        # checkpoints: the zones t_check1..4 (the countdown turns them on; no trigger uses them: the game's own
        # code moves the respawn) and the spawn points check_1..4 beside them
        self.checkpoints = [(f"t_check{i}", f"check_{i}") for i in range(1, 10)
                            if f"t_check{i}" in self.boxes and f"check_{i}" in self.nodes]
        self.checkpoint = None
        self.groups_done: set = set()
        self.groups_started: set = set()

    # -- messages -----------------------------------------------------------
    def _state(self, obj: str) -> bytes:
        t, flag = 0, 0
        if obj in self.anim:
            t, flag = int(self.anim[obj][0]) & 0xFFFFFFFF, self.anim[obj][1]
        ents = self.ents.get(obj, {})
        return (name_key(obj) + bytes([TEAM_NONE]) + struct.pack("<IIIIiI", 0, t, flag, 0, 0, 0)
                + bytes([1 if self.obj_on.get(obj, True) else 0]) + struct.pack("<I", len(ents))
                + b"".join(name_key(e) + bytes([1 if on else 0]) for e, on in ents.items()))

    def _event(self, name: str, actor: int, obj: str) -> bytes:
        n = name.encode("latin1")
        return b"\x98" + bytes([len(n)]) + n + struct.pack("<I", actor & 0xFFFFFFFF) + self._state(obj)

    def state_msgs(self) -> list:
        """Every object whose state changed from the file's: for late joiners."""
        objs = set(self.obj_on) | set(self.ents) | set(self.anim)
        return [b"\xc4" + self._state(o) for o in sorted(objs)]

    # -- the script ---------------------------------------------------------
    def _cond(self, name: str, t: dict, cond, now: float) -> bool:
        cname, params, expect = cond[0], cond[1], (cond[2] if len(cond) > 2 else True)
        if cname == "check_play_time":
            ms = float(params[1]) if len(params) > 1 else 0.0
            got = (now - self.enabled_at.get(name, now)) * 1000.0 >= ms
        elif cname == "lua_call_is_enable_trigger":
            got = self.enabled.get(params[0], False)
        elif cname == "lua_call_is_acted_trigger":
            got = params[0] in self.acted
        elif cname == "is_playing_animation":
            a = self.anim.get(t["bind"])
            got = not (a and a[2] > now)        # passes while the object is NOT moving
        else:
            got = True                           # client-side checks (is_alive, Mart's install) pass here
        return got == expect

    def fire(self, name: str, actor: int, now: float, depth: int = 0) -> bool:
        t = self.T.get(name)
        if t is None or depth > MAX_DEPTH or t["stand"] == "client":
            return False
        if not self.enabled.get(name, False):
            return False
        if not self.obj_on.get(t["obj"], True):
            return False                 # its trigger object is off (set_enable_trigger_object 0)
        if t["once"] and name in self.acted:
            return False
        if not all(self._cond(name, t, c, now) for c in t["conds"]):
            return False
        self.acted.add(name)
        self.fired_log.append(name)
        for fn, params in t["funcs"]:
            self._call(name, t, fn, params, actor, now, depth)
        if t["send"]:
            self.out.append(self._event(name, actor, t["obj"]))
        return True

    def _call(self, name, t, fn, params, actor, now, depth):
        if fn in ("lua_call_active_trigger_checked", "active_trigger"):
            child = params[0] if params else ""
            # the player goes along: as the actor, or as the one the object names (Mart's bombs: its planter; Dec 24, a
            # player, the cancel named nobody)
            passes_actor = len(params) > 1 and isinstance(params[1], list) and (
                params[1][0] == "actor" or params[1] == ["object", "user_index"])
            self.fire(child, actor if passes_actor else 0, now, depth + 1)
        elif fn == "lua_call_set_enable_trigger":
            target, on = params[0], str(params[1]).strip() not in ("0", "false")
            self.enabled[target] = on
            if on:
                self.enabled_at[target] = now
                self.acted.discard(target)
        elif fn == "set_enable_trigger_object":
            obj, on = params[0], str(params[1]).strip() not in ("0", "false")
            self.set_object(obj, on)
        elif fn == "lua_call_set_enable_entity":
            ent, on = params[0], str(params[1]).strip() not in ("0", "false")
            owner = params[2] if len(params) > 2 and isinstance(params[2], str) else t["obj"]
            self.ents.setdefault(owner, {})[ent] = on
        elif fn.startswith("start_animation") or fn == "move_to_object":
            obj = t["bind"]
            length = self.anim_s
            if fn == "move_to_object" and len(params) > 1:
                try:
                    length = float(params[1]) / 1000.0
                except (TypeError, ValueError):
                    pass
            flag = self.anim.get(obj, [0, 0, 0])[1]
            self.anim[obj] = [int(now * 1000), flag, now + length]
            for c in t.get("complete", []):
                self.pending.append((now + length, c, 0))
        elif fn == "finish_animation":
            obj = t["bind"]
            a = self.anim.get(obj, [0, 0, 0])
            self.anim[obj] = [int(now * 1000), 0 if a[1] else 1, now]
            if self.obj_clock is not None and t["obj"] != obj:
                self.anim[t["obj"]] = [int(self.obj_clock()), self.anim[obj][1], now]
        elif fn == "finish_game":
            if self.result is None:
                self.result = "naf"

    def set_object(self, obj: str, on: bool) -> None:
        if self.obj_on.get(obj, True) == on and obj in self.obj_on:
            return
        self.obj_on[obj] = on
        self.out.append(b"\xc4" + self._state(obj))

    # -- the round ----------------------------------------------------------
    def start(self, now: float) -> None:
        """The countdown: the mission's start chain and its checkpoints."""
        lua = self.m["lua"]
        self.started_at = now
        self.deadline = now + lua["limit_ms"] / 1000.0     # game_limit_time from the countdown on
        for n in self.T:
            self.enabled_at[n] = now
        # The countdown's main_start_misN first turns the object mis_tr_off off;
        # the map's own "game" trigger main_start_trg (polled from then on) then
        # can't reach main_mis_tr_off, the step that turns every mission part
        # off in the other modes (a trigger whose object is off doesn't fire).
        for n in lua["start_fires"]:
            self.fire(n, 0, now)
        for o in lua["start_enables"]:
            self.set_object(o, True)
        for r in self.rows:
            if r["on"] is None:
                self._start_row(r, now)

    def press(self, name: str, actor: int, now: float) -> bool:
        """An F press (ActTrigger input_f_<object>) from a player's game."""
        t = self.T.get(name)
        if t is None or not self.obj_on.get(t["obj"], True):
            return False
        return self.fire(name, actor, now)

    def note_plant(self, name: str, actor: int) -> None:
        """Who is planting which bomb, from what the players' games report."""
        if name.startswith(PLANT_START):
            self.planting[name[len(PLANT_START):]] = actor
            return
        for prefix in PLANT_ENDS:
            if name.startswith(prefix) and self.planting.get(name[len(prefix):]) == actor:
                self.planting.pop(name[len(prefix):], None)

    def give_up_plants(self, gone, now: float) -> None:
        """gone(account): dead or no longer here. Their half-planted bombs are free again for everyone."""
        for bomb, actor in list(self.planting.items()):
            if gone(actor):
                self.planting.pop(bomb, None)
                self.fire(PLANT_CANCEL + bomb, actor, now)

    def client_act(self, name: str, actor: int, now: float) -> bool:
        """A trigger event a player's game sent (ActTrigger 98 <name>). The
        players' games run their own halves (Mart's bomb planting: the F hold,
        the gauge, install_time) and report them; a reported trigger with a
        server half runs it, and a game-only one passes on the server
        triggers it calls (install_01 -> main_f_end1)."""
        t = self.T.get(name)
        if t is None:
            return False
        if name.startswith(PLANT_ENDS[:2]) and self.planting.get(name.rsplit("_", 1)[1], actor) != actor:
            return True                  # not theirs: it would free the bomb somebody else is planting
        self.note_plant(name, actor)
        if t["stand"] != "client":
            return self.press(name, actor, now)
        if not self.obj_on.get(t["obj"], True):
            return False
        done = False
        for fn, params in t["funcs"]:
            if fn in ("lua_call_active_trigger_checked", "active_trigger") and params:
                child = self.T.get(params[0])
                if child is not None and child["stand"] != "client":
                    done = self.fire(params[0], actor, now) or done
        return done

    def _start_row(self, r: dict, now: float) -> None:
        if r["start_at"] is not None:
            return
        r["start_at"] = now
        r["next_at"] = now + r["delay"]
        g = r["group"]
        if g not in self.groups_started:
            self.groups_started.add(g)
        if r.get("start"):
            self.fire(r["start"], 0, now)

    def tick(self, now: float, players: dict) -> None:
        """players: id -> (x, y, z) of each living mission player."""
        if self.result is not None:
            return
        if now >= self.deadline:
            self.result = self.m["lua"].get("lose_on_timeout") or "eden"
            return
        # zones: the first living player in
        for name in self.zone_triggers:
            t = self.T[name]
            box = self.boxes.get(t["obj"])
            if box is None or not self.obj_on.get(t["obj"], True) or not self.enabled.get(name):
                continue
            now_in = {pid for pid, p in players.items() if box.inside(p)}
            before = self.inside.get(name, set())
            self.inside[name] = now_in
            for pid in sorted(now_in - before):
                if self.fire(name, pid, now):
                    break
        # checkpoints reached (the furthest one counts)
        if self.started_at is not None:
            for i, (zone, spot) in enumerate(self.checkpoints):
                if not self.obj_on.get(zone, True):
                    continue
                if any(self.boxes[zone].inside(p) for p in players.values()):
                    if self.checkpoint is None or i > self.checkpoint:
                        self.checkpoint = i
        # waves let loose by their zones
        for r in self.rows:
            gst = r["on"]
            if r["start_at"] is not None or gst is None:
                continue
            if gst in self.gst_hit:
                self._start_row(r, now)
                continue
            box = self.boxes.get(gst)
            if box is None or not self.obj_on.get(gst, True):
                continue
            if any(box.inside(p) for p in players.values()):
                self.gst_hit.add(gst)
                for r2 in self.rows:
                    if r2["on"] == gst:
                        self._start_row(r2, now)
        # timers
        for name in self.game_triggers:
            t = self.T[name]
            if not self.enabled.get(name):
                continue
            step = max(t["update_ms"], 1) / 1000.0
            if now - self.polled.get(name, 0.0) < step:
                continue
            self.polled[name] = now
            self.fire(name, 0, now)
        # animations ending
        due = [p for p in self.pending if p[0] <= now]
        if due:
            self.pending = [p for p in self.pending if p[0] > now]
            for _, name, actor in sorted(due):
                self.fire(name, actor, now)
        # spawning
        for r in self.rows:
            if r["start_at"] is None or r["spawned"] >= r["count"] or r["next_at"] is None:
                continue
            if now < r["next_at"]:
                continue
            if r["population"] and r["alive"] >= r["population"]:
                continue
            node = self.nodes.get(r["at"]) if r["at"] else None
            if node is None:
                r["spawned"] = r["count"]
                continue
            r["spawned"] += 1
            r["alive"] += 1
            r["next_at"] = now + r["every"]
            self.spawns.append((r["i"], r["prop"], node, r["team"]))
        self._groups(now)

    def died(self, row_index: int, now: float) -> None:
        """An NPC of that wave row went down."""
        if 0 <= row_index < len(self.rows):
            r = self.rows[row_index]
            r["alive"] = max(0, r["alive"] - 1)
            r["dead"] += 1
            self._groups(now)

    def _groups(self, now: float) -> None:
        by = {}
        for r in self.rows:
            by.setdefault(r["group"], []).append(r)
        last = max(by) if by else None
        for g, rows in sorted(by.items()):
            if g in self.groups_done:
                continue
            gated = [r for r in rows if r["on"] is not None or r["count"] > 0]
            if not gated or any(r["start_at"] is None for r in gated):
                continue
            if any(r["spawned"] < r["count"] or r["alive"] > 0 for r in rows):
                continue
            self.groups_done.add(g)
            for r in rows:
                if r.get("final"):
                    self.fire(r["final"], 0, now)
            if g == last and self.result is None:
                self.result = "naf"

    def respawn_spot(self):
        """Where a player comes back: the furthest checkpoint reached (check_N), else the mission's start."""
        if self.checkpoint is not None:
            return list(self.nodes[self.checkpoints[self.checkpoint][1]]["pos"])
        for name in self.m["lua"].get("spawn_pos") or []:
            if name in self.nodes:
                return list(self.nodes[name]["pos"])
        return None

    def take(self) -> tuple:
        out, sp = self.out, self.spawns
        self.out, self.spawns = [], []
        return out, sp
