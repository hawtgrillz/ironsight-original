# SPDX-License-Identifier: AGPL-3.0-only
"""Test player ("probe") for this server.

Runs ON the game server machine (it talks to 127.0.0.1), signs in with its own
test account, queues Quick Play Team Deathmatch, plays against the bots for a
while the way a player's game does (movement states 30 times a second, shots,
hits on bots, respawns after dying), leaves, and writes a JSON report of what
the server did and anything that looked wrong.

  python3 tools/probe_client.py --server server --data data \
      --state probe-state --out report.json [--seconds 90]

Every message format here was copied from real players' traffic in the
server's own logs (Oct 22): the login handshake, lobby requests, EnterGame,
ControlCharacter 84, WeaponFire F1, HitInfo 90, CharacterResurrection 8D.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import random
import secrets
import socket
import ssl
import struct
import sys
import threading
import time

PORTS = {"auth": 32446, "primary": 32443, "channel": 32444, "udp": 32445}
HOST = "127.0.0.1"
LANES_HOST = HOST     # --lanes-host: play on another (regional) server, signed in here
ROUND_MODES = (5, 59)
FFA_MODES = (2, 71)                # Search and Destroy: no respawn until the next round
# the account it plays with: --user and --handle, or the first of the settings' "password_only_accounts" (an account that needs no
# Discord), else this one
USERNAME = "TestPlayer"
HANDLE = "TestPlayer"

# HitInfo hitbox codes (bots.HITBOX_PARTS): chest
CHEST = bytes.fromhex("0000c024118750")
HEAD = bytes.fromhex("0000003000c441")
WEAPON = 1                          # AK-12 (every account has it)
FINGERPRINT = (b"&{00000000-0000-0000-0000-00000000PROBE}\x1102:00:00:00:00:01)Disk&Ven_PROBE&Prod_TEST_0000")


def settings_account(data: str):
    """The first name in "password_only_accounts" of the server's own settings, or None."""
    try:
        with open(os.path.join(data, "match_settings.json"), encoding="utf-8") as fh:
            names = json.load(fh).get("password_only_accounts")
        return next((n for n in names or () if isinstance(n, str) and n), None)
    except (OSError, ValueError, AttributeError, TypeError):
        return None


class Report:
    def __init__(self):
        self.t0 = time.time()
        self.steps = []
        self.problems = []
        self.counts = {}
        self.timings = {}
        self.lock = threading.Lock()

    def step(self, text):
        with self.lock:
            self.steps.append([round(time.time() - self.t0, 2), text])

    def problem(self, text):
        with self.lock:
            if text not in self.problems:
                self.problems.append(text)
            self.steps.append([round(time.time() - self.t0, 2), "PROBLEM: " + text])

    def count(self, key, n=1):
        with self.lock:
            self.counts[key] = self.counts.get(key, 0) + n

    def doc(self):
        return {"time": self.t0, "seconds": round(time.time() - self.t0, 1), "ok": not self.problems,
                "problems": self.problems, "counts": self.counts, "timings": self.timings,
                "steps": self.steps[-300:]}


# ---------------------------------------------------------------- transport
class Lane:
    """One TLS lane connection: preface, then retail frames."""

    def __init__(self, cred, lane, port, rep, name):
        from ironsight_retail.protocol import FrameDecoder, encode_frame
        from ironsight_retail.relay_identity import encode_tcp_preface
        self.encode_frame = encode_frame
        self.rep, self.name = rep, name
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        raw = socket.create_connection((LANES_HOST, port), timeout=10)
        self.sock = ctx.wrap_socket(raw, server_hostname="game.sightline.internal")
        self.sock.sendall(encode_tcp_preface(cred, lane))
        # One TLS connection, two threads (reader, senders): OpenSSL must not
        # read and write it at the same time (a frame sent while the reader
        # sat in recv was lost: sweep run 9, Oct 22). Non-blocking, and every
        # TLS call under one lock, as the server does.
        self.io_lock = threading.Lock()
        self.sock.setblocking(False)
        self.decoder = FrameDecoder()
        self.inbox = []
        self.cv = threading.Condition()
        self.closed = False
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        import select
        try:
            while True:
                with self.io_lock:
                    try:
                        data = self.sock.recv(65536)
                    except (ssl.SSLWantReadError, ssl.SSLWantWriteError, BlockingIOError):
                        data = None
                if data is None:
                    select.select([self.sock], [], [], 0.2)
                    continue
                if not data:
                    break
                frames = self.decoder.feed(data)
                with self.cv:
                    self.inbox.extend((time.time(), f.payload) for f in frames)
                    self.cv.notify_all()
        except (OSError, ValueError):
            pass
        with self.cv:
            self.closed = True
            self.cv.notify_all()

    def send(self, payload: bytes):
        import select
        view = memoryview(self.encode_frame(payload))
        end = time.time() + 10
        while view:
            with self.io_lock:
                try:
                    view = view[self.sock.send(view):]
                    continue
                except (ssl.SSLWantReadError, ssl.SSLWantWriteError, BlockingIOError):
                    pass
            if time.time() > end:
                raise OSError("send timed out")
            select.select([], [self.sock], [], 0.1)

    def wait(self, op: int, timeout=5.0, prefix: bytes | None = None):
        """The first frame with this opcode (and prefix) received so far or
        within timeout; it is removed from the inbox."""
        end = time.time() + timeout
        with self.cv:
            while True:
                for i, (t, p) in enumerate(self.inbox):
                    if p and p[0] == op and (prefix is None or p.startswith(prefix)):
                        del self.inbox[i]
                        return p
                left = end - time.time()
                if left <= 0 or self.closed:
                    return None
                self.cv.wait(left)

    def drain(self):
        with self.cv:
            out, self.inbox = self.inbox, []
        return out

    def close(self):
        try:
            self.sock.close()
        except OSError:
            pass


class UDP:
    def __init__(self, cred, rep):
        from ironsight_retail.relay_identity import (RelayDirection, UDPEnvelopeMode,
                                                     encode_udp_datagram, verify_udp_datagram)
        self.enc, self.ver = encode_udp_datagram, verify_udp_datagram
        self.dir, self.mode = RelayDirection, UDPEnvelopeMode
        self.cred, self.rep = cred, rep
        self.epoch = os.urandom(16)
        self.seq = 0
        self.counter = 0
        self.key = bytes(8)
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.settimeout(0.5)
        self.handlers = []
        self.stop = False
        threading.Thread(target=self._read, daemon=True).start()

    def send_inner(self, inner: bytes, first=False):
        self.counter += 1
        kind, frame_type = (3, 3) if first else (1, 0)
        body = self.key + bytes([frame_type]) + struct.pack("<H", len(inner)) + inner
        raw = bytes([kind]) + struct.pack("<H", len(body)) + body + struct.pack("<I", self.counter)
        self.seq += 1
        wire = self.enc(self.cred, self.seq, self.dir.CLIENT_TO_SERVER, raw,
                        mode=self.mode.ENCRYPTED_V2, nonce_epoch=self.epoch)
        self.sock.sendto(wire, (LANES_HOST, PORTS["udp"]))

    def _read(self):
        while not self.stop:
            try:
                data, _ = self.sock.recvfrom(65535)
            except socket.timeout:
                continue
            except OSError:
                break
            try:
                env = self.ver(data, self.cred, expected_mode=self.mode.ENCRYPTED_V2,
                               expected_direction=self.dir.SERVER_TO_CLIENT)
            except Exception:
                self.rep.count("udp_unverified")
                continue
            raw = env.payload
            if len(raw) < 14:
                continue
            n = struct.unpack_from("<H", raw, 12)[0]
            inner = raw[14:14 + n]
            for h in self.handlers:
                try:
                    h(time.time(), inner)
                except Exception as exc:
                    self.rep.problem(f"probe error handling UDP {inner[:1].hex()}: {exc}")


# ---------------------------------------------------------------- helpers
def read_ref(b, o, with_item=True):
    base = struct.unpack_from("<H", b, o)[0]
    if base == 0xFFFF:
        return o + 2
    return o + (12 if with_item else 10)


def loadout_end(b, o):
    """End offset of a loadout block (same walk as login_flow.parse_loadout_block)."""
    o += 1
    o = read_ref(b, o)
    for _ in range(4):
        o = read_ref(b, o)
    for _ in range(10):
        o = read_ref(b, o)
    for _ in range(13):
        if struct.unpack_from("<H", b, o)[0] == 0xFFFF:
            o += 2
            continue
        o = read_ref(b, o)
        has = b[o]
        o += 1
        if has == 1:
            for _ in range(5):
                o = read_ref(b, o)
    for _ in range(3):
        o = read_ref(b, o, False)
    for _ in range(3):
        o = read_ref(b, o)
    for _ in range(3):
        o = read_ref(b, o, False)
    o += 4 + 28 + 1
    o += 1 + b[o]           # the role string: u8 length + one byte a character ("gungame_player")
    o += 1
    return o


def block_pos(payload, at):
    try:
        end = loadout_end(payload, at)
        tail = 35          # 35 + the role string's length (GunGame: "gungame_player")
        if end >= 2 and payload[end - 2] != 0:
            for n in range(1, 33):
                i = end - 2 - n
                if i >= 0 and payload[i] == n and all(0x20 < c < 0x7F for c in payload[i + 1:end - 1]):
                    tail = 35 + n
                    break
        return list(struct.unpack_from("<3f", payload, end - tail + 8))
    except Exception:
        return None


C7_BLOCKS = ((0x02, 25), (0x20, 12), (0x04, 15), (0x08, 12))


def c7_entries(p):
    out, o = [], 1
    while o + 6 <= len(p):
        fl = p[o]
        ent = struct.unpack_from("<I", p, o + 1)[0]
        ln = 6 + sum(size for bit, size in C7_BLOCKS if fl & bit)
        if fl == 0x10:
            ln = 6 + 16
        if o + ln > len(p):
            break
        out.append((fl, ent, p[o:o + ln]))
        o += ln
    return out


def yaw_to(src, dst):
    return int(math.atan2(-(dst[0] - src[0]), dst[2] - src[2]) / (2 * math.pi) * 65536) & 0xFFFF


# ---------------------------------------------------------------- the probe
class Probe:
    def __init__(self, args):
        self.args = args
        self.rep = Report()
        self.entity = None
        self.account = None
        self.pos = None
        self.door_events = {}
        self.yaw = 0
        self.alive = True
        self.died_at = None
        self.respawn_sent = None
        self.seq = 0
        self.clock = None            # (game clock ms, monotonic) from Pingtime
        self.bots = {}               # entity -> {"pos", "t", "moving", "dead"}
        self.my_team = None
        self.bot_team = {}
        self.pending_hits = {}       # target -> time sent
        self.hit_lat = []
        self.kills = 0
        self.deaths = 0
        self.fired_since_spawn = False
        self.protect_cancelled = False
        self.last_hp = {}
        self.first_hit = {}          # victim -> (time, hits) of our first hit this life
        self.hit_on_me = None        # [time of the first bot hit this life, hits]
        self.ttk = []                # our kills: [seconds from first hit, hits]
        self.ttd = []                # our deaths: [seconds from first bot hit, hits]
        self.last_move = time.time()
        self.protected = {}          # entity -> spawn protection end (ba)
        self.burst_left = 0
        self.finished_at = None
        self.killed = set()          # entities killed this round (ae)
        self.humans = set()          # real players' entities (never targets)
        self.old_entities = set()    # entities we had before a class change or respawn
        self.human_seen = None
        self.drops = {}              # object -> [kind, time seen, pickup sent at]
        self.class_sent = None
        self.next_melee = time.time() + 20
        self.melee_pending = {}      # target -> (time, heavy, hp before)
        self.lock = threading.Lock()

    # -- clock
    def game_clock(self):
        if self.clock is None:
            return 0
        c, t = self.clock
        return (c + int((time.monotonic() - t) * 1000)) & 0xFFFFFFFF

    def tested_maps(self) -> dict:
        try:
            return json.load(open(os.path.join(self.args.state, "maps_tested.json")))
        except (OSError, ValueError):
            return {}

    def note_map(self, m) -> None:
        d = self.tested_maps()
        d[str(m)] = time.time()
        path = os.path.join(self.args.state, "maps_tested.json")
        with open(path + ".tmp", "w") as fh:
            json.dump(d, fh)
        os.replace(path + ".tmp", path)

    # -- sign in
    def prefer_maps(self) -> list:
        """Its settings' "prefer_maps": vote for these when offered."""
        try:
            with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "deploy", "probe.json")) as fh:
                return [int(m) for m in json.load(fh).get("prefer_maps", [])]
        except (OSError, ValueError, TypeError):
            return []

    def watch_events(self) -> list:
        """Its settings' "watch_events": trigger event names containing
        any of these are timed however many others came first."""
        if not hasattr(self, "_watch"):
            try:
                with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "deploy", "probe.json")) as fh:
                    self._watch = [str(w) for w in json.load(fh).get("watch_events", [])]
            except (OSError, ValueError, TypeError):
                self._watch = []
        return self._watch

    def map_triggers(self) -> dict:
        """The server's map trigger chains for this match's map (map_triggers.json)."""
        try:
            with open(os.path.join(self.args.server, "sightline_dev", "map_triggers.json")) as fh:
                return json.load(fh).get(str(self.rep.timings.get("map")), {})
        except (OSError, ValueError):
            return {}

    def map_zones(self) -> dict:
        """The map's walk-through doors (map_zones.json)."""
        try:
            with open(os.path.join(self.args.server, "sightline_dev", "map_zones.json")) as fh:
                return json.load(fh).get(str(self.rep.timings.get("map")), {})
        except (OSError, ValueError):
            return {}

    def visit_zones(self, now):
        """Stand in each walk-through door's zone for 1.5 s, then back where we
        were for 1.5 s; record the door events (98 <door>_enter / _leave) that
        come back (a * marks one that named someone else, e.g. a bot that was
        already in the doorway)."""
        st = getattr(self, "_zones", None)
        if st is None:
            zones = self.map_zones()
            st = self._zones = {"todo": sorted(zones.items()), "phase": None, "out": {}}
            if zones:
                self.rep.step(f"door zones to visit: {sorted(zones)}")
        trig = getattr(self, "_trig", None)
        if st["phase"] is None:
            if not st["todo"] or not self.alive or self.pos is None:
                return
            if trig is not None and (trig["names"] or trig["pending"]):
                return          # the pressed triggers first
            door, z = st["todo"].pop(0)
            x0, x1, y0, _y1, z0, z1 = z["box"]
            st["home"] = list(self.pos)
            self.pos = [(x0 + x1) / 2.0, y0 + 80.0, (z0 + z1) / 2.0]
            st["phase"] = ("in", door, now)
            return
        kind, door, t0 = st["phase"]
        if now - t0 < 1.5:
            return
        if kind == "in":
            self.pos = st["home"]
            st["phase"] = ("out", door, now)
            return
        got = self.door_events.get(door, [])
        st["out"][door] = got
        self.rep.timings["door_zones"] = st["out"]
        if not got:
            self.rep.problem(f"door zone {door}: no door events back")
        st["phase"] = None

    def press_triggers(self, now):
        """Press each of the map's object triggers in turn (2.5 s apart) and
        record how many trigger events (98) come back within 2 s."""
        st = getattr(self, "_trig", None)
        if st is None:
            names = sorted(self.map_triggers())
            st = self._trig = {"names": names, "next": now, "pending": None, "out": {}}
            if names:
                self.rep.step(f"map triggers to press: {names}")
        pend = st["pending"]
        if pend is not None and now - pend[1] >= 2.0:
            got = self.rep.counts.get("tcp_in_98", 0) - pend[2]
            st["out"][pend[0]] = got
            self.rep.timings["map_triggers"] = st["out"]
            # the two ends of one object (input_f_cable_a01 / _a02) share it:
            # a press while it still moves from the other end is ignored, as
            # on the official servers (map_triggers: is_playing_animation)
            # Buttons can share objects with other buttons too (Cruise's five
            # barrier buttons all move the same barriers, ~8 s a press): a
            # press soon after one that worked may find them still moving.
            obj = pend[0].rstrip("0123456789")
            moving = any((o == obj and pend[1] - t < 35.0) or pend[1] - t < 10.0
                         for o, t in st.setdefault("pressed", []) if (o, t) != (obj, pend[1]))
            if got == 0 and moving:
                self.rep.step(f"map trigger {pend[0]}: ignored while the objects move (as official)")
            elif got == 0:
                self.rep.problem(f"map trigger {pend[0]}: no trigger events back")
            if got:
                st["pressed"].append((obj, pend[1]))
            st["pending"] = None
        if st["pending"] is None and st["names"] and now >= st["next"]:
            name = st["names"].pop(0)
            n = name.encode()
            self.game.send(b"\x98" + bytes([len(n)]) + n + struct.pack("<I", self.account) + bytes(30))
            st["pending"] = (name, now, self.rep.counts.get("tcp_in_98", 0))
            st["next"] = now + 2.5

    def sign_in(self):
        from ironsight_retail.auth_client import AuthClient, AuthClientError
        from sightline_dev.certs import ensure_certificate
        from pathlib import Path
        _c, _k, pin = ensure_certificate(Path(self.args.data) / "certs", "auth", ())
        client = AuthClient(HOST, PORTS["auth"], pin, timeout=10)
        path = os.path.join(self.args.state, "test_account.json")
        old = os.path.join(self.args.state, "probe_account.json")
        if os.path.exists(old) and not os.path.exists(path):
            os.replace(old, path)
        try:
            acct = json.load(open(path))
        except (OSError, ValueError):
            acct = {"user": USERNAME, "password": secrets.token_urlsafe(18)}
            res = client.register(acct["user"], acct["password"], HANDLE)
            with open(path, "w") as fh:
                json.dump(acct, fh)
            os.chmod(path, 0o600)
            self.rep.step("registered the test account")
            return res
        try:
            return client.login(acct["user"], acct["password"])
        except AuthClientError as exc:
            raise RuntimeError(f"test account login failed: {exc}")

    def run(self):
        rep = self.rep
        try:
            self._run()
        except Exception as exc:
            import traceback
            rep.problem(f"probe stopped: {type(exc).__name__}: {exc}")
            rep.step(traceback.format_exc()[-800:])
        return rep.doc()

    def _run(self):
        from ironsight_retail.relay_identity import RelayLane
        rep = self.rep
        t = time.time()
        auth = self.sign_in()
        self.account = auth.profile.account_id
        cred = auth.credential
        rep.timings["sign_in_ms"] = round((time.time() - t) * 1000)
        rep.step(f"signed in as account {self.account}")

        # login handshake on the primary lane
        t = time.time()
        prim = Lane(cred, RelayLane.PRIMARY, PORTS["primary"], rep, "primary")
        if prim.wait(0x26, 5, b"\x26\x00") is None:
            rep.problem("no version request (26 00) after connecting")
            return
        prim.send(bytes.fromhex("2600010001003703"))
        if prim.wait(0x26, 5, b"\x26\x01") is None:
            rep.problem("no certify request (26 01)")
            return
        prim.send(b"\x26\x01" + FINGERPRINT)
        if prim.wait(0x26, 5, b"\x26\x02") is None:
            rep.problem("no login result (26 02)")
            return
        rep.timings["login_ms"] = round((time.time() - t) * 1000)
        rep.step("login handshake done")

        # lobby
        chan = Lane(cred, RelayLane.CHANNEL, PORTS["channel"], rep, "channel")
        for h in ("6c67", "3d", "4803", "6c04", "702d", "7028", "190a"):
            chan.send(bytes.fromhex(h))
            time.sleep(0.05)
        time.sleep(1.0)
        for _t, p in chan.drain():
            # CharacterStat 29, the wallet: u32 exp, u16 level, u32, u32 GP,
            # u32 chips, u32 cash (with progression on)
            if p[:1] == b"\x29" and len(p) >= 23:
                xp, level, _x, gp, chips, cash = struct.unpack_from("<IHIIII", p, 1)
                rep.timings["wallet"] = {"xp": xp, "level": level, "gp": gp, "chips": chips}
        t = time.time()
        q = bytearray(bytes.fromhex("4100010101000000036e6165000000000000000000"))   # Quick Play: TDM
        q[3] = self.args.mode
        chan.send(bytes(q))
        room = chan.wait(0x41, 5)
        if room is None:
            rep.problem("no Quick Play room reply (41)")
            return
        mode = room[7] if len(room) > 7 else None
        rep.step(f"room mode {mode}")
        rep.timings["mode"] = mode
        if mode != self.args.mode:
            rep.problem(f"queued mode {self.args.mode}, room says mode {mode}")
        chan.send(b"\x46")
        sb = chan.wait(0x46, 5)
        wait_s = struct.unpack_from("<I", sb, 1)[0] if sb and len(sb) >= 5 else None
        rep.step(f"standby countdown {wait_s} s")
        # Map vote: pick the candidate this test player has played least
        # recently, so repeated runs cover every map.
        lst = chan.wait(0x43, 3)
        if lst and len(lst) >= 3:
            n = struct.unpack_from("<H", lst, 1)[0]
            maps = [struct.unpack_from("<I", lst, 3 + 4 * i)[0] for i in range(n) if 3 + 4 * i + 4 <= len(lst)]
            tested = self.tested_maps()
            if maps:
                pick = min(maps, key=lambda m: (tested.get(str(m), 0), random.random()))
                prefer = [m for m in maps if m in self.prefer_maps()]
                if prefer:
                    pick = min(prefer, key=lambda m: (tested.get(str(m), 0), random.random()))
                time.sleep(1.0)
                chan.send(b"\x42" + struct.pack("<I", pick))
                rep.step(f"map vote: {maps}, voted {pick}")
        start = chan.wait(0x50, (wait_s or 20) + 15)
        if start is None:
            rep.problem("the match never started (no 50 StartGame)")
            return
        rep.timings["queue_to_start_ms"] = round((time.time() - t) * 1000)
        if len(start) >= 23:
            rep.timings["map"] = struct.unpack_from("<I", start, 19)[0]
            self.note_map(rep.timings["map"])
        for pct in range(10, 100, 10):
            chan.send(bytes([0x94, pct]))
            time.sleep(0.05)

        # enter the match on a new primary connection
        game = Lane(cred, RelayLane.PRIMARY, PORTS["primary"], rep, "game")
        t = time.time()
        game.send(b"\x77" + bytes(8) + struct.pack("<I", self.account) + bytes(2))
        eg = game.wait(0x77, 10)
        if eg is None or len(eg) < 24:
            rep.problem("no EnterGame reply (77)")
            return
        rep.timings["enter_game_ms"] = round((time.time() - t) * 1000)
        udp_key = eg[3:11]
        self.entity = struct.unpack_from("<I", eg, 16)[0]
        self.my_team = eg[23]
        self.pos = block_pos(eg, 23)
        rep.step(f"in the match: entity {self.entity:#x}, team {self.my_team}, spawn {self.pos}")
        if self.pos is None:
            rep.problem("could not read the spawn position from EnterGame")
            self.pos = [0.0, 0.0, 0.0]
        game.send(b"\x93")
        game.send(bytes.fromhex("85001404000000"))
        game.send(b"\xa9")
        game.send(b"\x94")
        game.send(b"\xf3" + struct.pack("<I", self.entity) + b"\x14\x00")

        udp = UDP(cred, rep)
        udp.key = udp_key
        udp.handlers.append(self.on_udp)
        udp.send_inner(b"\x78" + bytes(8) + struct.pack("<I", self.account), first=True)
        self.udp, self.game = udp, game
        self.chan = chan

        threading.Thread(target=self.tcp_loop, daemon=True).start()
        end = time.time() + self.args.seconds
        next_move = time.time()
        next_shot = time.time() + 3.0
        first_c7 = None
        while time.time() < end and not game.closed:
            if self.finished_at and time.time() - self.finished_at > 3:
                break
            if self.human_seen:
                break
            now = time.time()
            if now >= next_move:
                self.send_state()
                next_move += 1 / 30
            if self.alive and now >= next_shot and not self.args.afk:
                next_shot = now + self.shoot()
            if (not self.alive and self.died_at and self.deaths % 2 == 1 and now - self.died_at > 0.6
                    and getattr(self, "dead_class_for", None) != self.died_at):
                # every other death: change class on the death screen, as players do
                self.dead_class_for = self.died_at
                game.send(b"\x92\x05\x02")
                rep.count("class_change_while_dead")
            if (not self.alive and self.died_at and self.respawn_sent is None and now - self.died_at > 1.2
                    and self.args.mode not in ROUND_MODES):
                game.send(b"\x8d\x00")
                self.respawn_sent = now
                rep.step("asked to respawn (8d 00)")
            if self.respawn_sent and now - self.respawn_sent > 6 and not self.alive:
                rep.problem("no respawn within 6 s of asking")
                self.respawn_sent = now
            if first_c7 is None and self.rep.counts.get("c7_in"):
                first_c7 = now
            if self.class_sent is None and first_c7 and now - first_c7 > 0.5:
                # pick a class the way the game does right after loading (92 05 lo)
                self.class_sent = now
                self.old_entity = self.entity
                game.send(b"\x92\x05\x01")
            if self.class_sent and now - self.class_sent > 3 and self.old_entity == self.entity \
                    and not self.rep.counts.get("class_change_no_new_entity"):
                self.rep.count("class_change_no_new_entity")
                self.rep.problem("class change (92) answered without a new entity")
            if not self.args.afk:
                self.pickups(now)
            if first_c7 and now - first_c7 > 4.0 and not self.args.afk:
                self.press_triggers(now)
                self.visit_zones(now)
            if self.alive and now >= self.next_melee and not self.args.afk:
                self.next_melee = now + self.melee()
            time.sleep(0.005)
        self.finish()

    def is_enemy(self, e) -> bool:
        """Bots only: everyone in Free-for-all, the other team otherwise."""
        if e in self.humans:
            return False
        return self.args.mode in FFA_MODES or self.bot_team.get(e) != self.my_team

    def round_decided(self) -> bool:
        """Search and Destroy: one side is all dead and the round is over
        (everyone waits for the next round; nobody is stuck)."""
        if self.args.mode not in ROUND_MODES:
            return False
        for team in (0, 1):
            members = [e for e, t in self.bot_team.items() if t == team and e in self.bots]
            if team == self.my_team:
                if self.alive or not all(e in self.killed for e in members):
                    continue
                return True
            if members and all(e in self.killed for e in members):
                return True
        return False

    # -- outgoing
    def pickups(self, now):
        """Pick up each drop once, a second after it appears (the server
        does not check the distance); the answer must name our entity."""
        for obj, d in list(self.drops.items()):
            kind, seen, sent = d
            if sent is None and now - seen > 1.0 and self.alive:
                d[2] = now
                self.game.send(b"\xb3" + struct.pack("<I", obj))
                self.rep.count(f"pickups_sent_{kind}")
            elif sent is not None and now - sent > 1.0:
                self.drops.pop(obj, None)
                self.rep.count(f"pickups_unanswered_{kind}")

    def melee(self):
        """A knife hit on the nearest live enemy bot that has full health:
        heavy and light in turn. Heavy must kill (100 damage), light must
        not (the knife's lower damage). Returns the delay to the next try."""
        with self.lock:
            live = [(e, b) for e, b in self.bots.items()
                    if not b.get("dead") and b.get("pos") and time.time() - b["t"] < 1.0
                    and self.is_enemy(e)
                    and self.last_hp.get(e, 100.0) >= 100.0
                    and self.protected.get(e, 0) < time.time()]
        if not live:
            return 2.0
        e, b = min(live, key=lambda eb: math.dist(eb[1]["pos"], self.pos))
        heavy = self.rep.counts.get("melee_heavy_sent", 0) <= self.rep.counts.get("melee_light_sent", 0)
        msg = (b"\x91" + struct.pack("<II", e, self.entity) + bytes(36) + b"\x03\x06"
               + struct.pack("<f", 80.0) + b"\x00" + CHEST + bytes([1 if heavy else 0])
               + struct.pack("<H", 240) + struct.pack("<I", self.game_clock()))
        self.udp.send_inner(msg)
        self.melee_pending[e] = (time.time(), heavy)
        self.rep.count("melee_heavy_sent" if heavy else "melee_light_sent")
        return 15.0

    def walk(self):
        """Run toward the nearest enemy (straight line, walls ignored) and stop
        at about 11 m, the distance low-level players fight at."""
        now = time.time()
        dt, self.last_move = min(now - self.last_move, 0.1), now
        if not self.alive or not self.args.walk:
            return 0.0
        if getattr(self, "_zones", None) and self._zones.get("phase"):
            return 0.0          # standing in (or next to) a door zone
        if self.class_sent is None or now - self.class_sent < 1.5:
            return 0.0          # picking a class at the spawn first (applies only before moving)
        with self.lock:
            live = [b["pos"] for e, b in self.bots.items()
                    if not b.get("dead") and b.get("pos") and now - b["t"] < 1.0
                    and self.is_enemy(e)]
        if not live:
            return self.strafe(dt)
        tgt = min(live, key=lambda q: math.dist(q, self.pos))
        dx, dz = tgt[0] - self.pos[0], tgt[2] - self.pos[2]
        d = math.hypot(dx, dz)
        self.yaw = yaw_to(self.pos, tgt)
        if d < 1100:
            return self.strafe(dt)
        step = min(450.0 * dt, d - 1100)
        self.pos[0] += dx / d * step
        self.pos[2] += dz / d * step
        self.pos[1] += (tgt[1] - self.pos[1]) * min(1.0, step / d)
        return 450.0

    def strafe(self, dt):
        """Side to side, 2 m each way, as players do in a fight or while
        waiting (a player standing still keeps the bots from starting)."""
        phase = int(time.time() / 2.0) % 2
        step = 200.0 * dt * (1 if phase else -1)
        a = self.yaw / 65536 * 2 * math.pi
        self.pos[0] += math.cos(a) * step
        self.pos[2] += math.sin(a) * step
        return 200.0

    def send_state(self):
        self.seq = (self.seq + 1) & 0xFF
        speed = self.walk()
        x, y, z = self.pos
        block = (b"\x10" + struct.pack("<If", 1 if speed else 0, speed)
                 + struct.pack("<3h", int(x), int(y), int(z)) + struct.pack("<HHH", 0, self.yaw, 0)
                 + struct.pack("<I", self.game_clock()))
        aim = bytes(4) + struct.pack("<f", -4.0) + bytes(4)
        inner = b"\x84" + bytes([self.seq, 0x22]) + struct.pack("<I", self.entity) + block + aim
        self.udp.send_inner(inner)
        self.rep.count("states_out")

    def shoot(self):
        """One shot at the nearest live bot in range; returns the delay to the next."""
        with self.lock:
            live = [(e, b) for e, b in self.bots.items()
                    if not b.get("dead") and b.get("pos") and time.time() - b["t"] < 1.0
                    and self.is_enemy(e)]
        if not live:
            return 0.5
        e, b = min(live, key=lambda eb: math.dist(eb[1]["pos"], self.pos))
        d = math.dist(b["pos"], self.pos)
        if d > 4000:
            return 0.5
        self.yaw = yaw_to(self.pos, b["pos"])
        src = [int(v) for v in self.pos]
        dst = [int(v) for v in b["pos"]]
        self.udp.send_inner(b"\xf1" + struct.pack("<I3h3h", self.entity, src[0], src[1] + 150, src[2],
                                                  dst[0], dst[1] + 120, dst[2]) + bytes(10))
        self.rep.count("shots")
        if not self.fired_since_spawn:
            self.fired_since_spawn = time.time()
        if self.burst_left <= 0:
            self.burst_left = random.randint(6, 12)
        self.burst_left -= 1
        pause = 0.09 if self.burst_left > 0 else random.uniform(1.1, 2.2)
        if random.random() < self.args.hit_rate:
            if b.get("hp") == 0.0:
                self.rep.count("hits_sent_after_lethal")
                return pause
            if self.protected.get(e, 0) > time.time() + 0.15:
                self.rep.count("hits_sent_on_protected")
                return pause
            part = HEAD if random.random() < 0.1 else CHEST
            hit = (b"\x90" + struct.pack("<II", e, self.entity) + struct.pack("<H", WEAPON) + bytes(36)
                   + b"\x03\x01" + struct.pack("<f", d) + b"\x00" + part
                   + struct.pack("<I", self.game_clock()) + b"\x00")
            self.udp.send_inner(hit)
            with self.lock:
                self.pending_hits.setdefault(e, []).append(time.time())
                fh = self.first_hit.setdefault(e, [time.time(), 0])
                fh[1] += 1
            self.rep.count("hits_sent")
        return pause

    # -- incoming
    def on_udp(self, t, inner):
        op = inner[0]
        if op == 0xC7:
            self.rep.count("c7_in")
            with self.lock:
                for fl, ent, e in c7_entries(inner):
                    if ent == self.entity or not fl & 0x02 or len(e) < 27:
                        continue
                    mf, sp = struct.unpack_from("<If", e, 7)
                    pos = list(struct.unpack_from("<3h", e, 15))
                    dead = (mf & 0xFFFF) == 0x0300 and (mf >> 24) != 0
                    b = self.bots.setdefault(ent, {})
                    now = time.time()
                    moved = bool(b.get("pos")) and math.dist(b["pos"], pos) > 2
                    if moved:
                        self.rep.count("bot_states_displaced")
                    if dead or b.get("dead") or moved or self.round_decided():
                        b["still_since"] = now
                    else:
                        since = b.setdefault("still_since", now)
                        if now - since > 12 and not b.get("stuck_noted"):
                            b["stuck_noted"] = True
                            self.rep.count("bots_stuck")
                            who = ("our own old entity" if ent in self.old_entities else
                                   "a real player" if ent in self.humans else
                                   "a bot" if ent in self.bot_team else "an unknown entity")
                            self.rep.problem(f"{who} ({ent:#x}) stood still for 12 s at {pos}")
                    b.update(pos=pos, t=now, dead=dead)
                    self.rep.count("bot_states")
                    if sp > 0.05 and not dead:
                        self.rep.count("bot_states_moving")
        elif op == 0xBF:
            self.on_tcp(inner)          # (the same message, whichever way it came)
        elif op == 0xF1:
            self.rep.count("enemy_shots_seen")
            if len(inner) != 39:
                self.rep.problem(f"WeaponFire from the server is {len(inner)} bytes (official: 39)")

    def tcp_loop(self):
        while not self.game.closed:
            p = None
            with self.game.cv:
                if self.game.inbox:
                    _t, p = self.game.inbox.pop(0)
                else:
                    self.game.cv.wait(0.2)
            if p:
                try:
                    self.on_tcp(p)
                except Exception as exc:
                    self.rep.problem(f"probe error handling {p[:1].hex()}: {exc}")

    def on_tcp(self, p):
        op = p[0]
        rep = self.rep
        rep.count("tcp_in_%02x" % op)
        if op == 0x98 and len(p) > 2 + p[1] + 4:
            name = p[2:2 + p[1]].decode("latin1", "replace")
            if p[2 + p[1]:2 + p[1] + 4] == b"\0\0\0\0":
                # nobody's event: the map's own scripts (map_ambient.py)
                rep.count("map_script_events")
                first = rep.timings.setdefault("map_script_first", {})
                if len(first) < 40:
                    first.setdefault(name, round(time.time() - rep.t0, 1))
                if any(w in name for w in self.watch_events()):
                    rep.timings.setdefault("watched", {}).setdefault(name, round(time.time() - rep.t0, 1))
            for kind in ("enter", "leave"):
                if name.endswith("_" + kind):
                    pid = struct.unpack_from("<I", p, 2 + p[1])[0]
                    self.door_events.setdefault(name[:-len(kind) - 1], []).append(
                        kind + ("" if pid == self.account else "*"))
        if op == 0xAB and len(p) >= 13:
            pid, clock, ping = struct.unpack_from("<III", p, 1)
            if pid == self.account:
                self.clock = (clock, time.monotonic())
                if len(p) >= 19:
                    lost, recv = struct.unpack_from("<HH", p, 13)
                    rep.timings["last_pingtime"] = {"ping": ping, "lost": lost, "received": recv}
        elif op == 0xAF and len(p) > 10:
            try:
                at = 5
                name = p[at + 1:at + 1 + p[at]].decode("utf-16-le", "replace")
                at += 1 + p[at]                 # name
                at += 1 + p[at]                 # clan
                flag = p[at]
                at += 1
                if flag == 1:                   # NPC bot: prop and modifier names
                    at += 1 + p[at]
                    at += 1 + p[at]
                ent = struct.unpack_from("<I", p, at)[0]
                self.bot_team[ent] = p[at + 4]  # first byte of the loadout block
                if flag != 1 and not name.startswith("[BOT]"):
                    # a real player: never a target, and the test player
                    # leaves (it walks through walls; Oct 23, a player)
                    self.humans.add(ent)
                    if not self.human_seen:
                        self.human_seen = time.time()
                        rep.step(f"a real player ({name}) is in the match: leaving")
            except Exception:
                pass
        elif op == 0xBD and len(p) >= 11:
            old, flag, new = struct.unpack_from("<IBI", p, 1)
            with self.lock:
                if old in self.bot_team:
                    self.bot_team[new] = self.bot_team.pop(old)
                if old in self.killed:
                    self.killed.discard(old)
                self.bots.pop(old, None)
        elif op == 0xBF and len(p) >= 10:
            tgt, part, hp = struct.unpack_from("<IBf", p, 1)
            with self.lock:
                sent = self.pending_hits.get(tgt)
                now = time.time()
                while sent and now - sent[0] > 1.0:     # never answered
                    sent.pop(0)
                    rep.count("hits_unanswered")
                if sent:
                    self.hit_lat.append((now - sent.pop(0)) * 1000)
            if tgt == self.entity:
                rep.count("hit_by_bots")
                if self.hit_on_me is None:
                    self.hit_on_me = [time.time(), 0, []]
                self.hit_on_me[1] += 1
                if len(p) >= 24:
                    attacker = struct.unpack_from("<I", p, 14)[0]
                    weapon, dist = struct.unpack_from("<Hf", p, 18)
                    self.hit_on_me[2].append({"hp_left": round(hp, 1), "part": part, "attacker": attacker,
                                              "weapon": weapon, "distance": round(dist)})
            else:
                rep.count("hits_answered")
                self.last_hp[tgt] = hp
                # only our own knife's Attack answers the knife test (a bot
                # shooting the same bot in that second read as "67 HP left")
                mine = (len(p) >= 20 and struct.unpack_from("<I", p, 14)[0] == self.entity
                        and struct.unpack_from("<H", p, 18)[0] == 240)
                mp = self.melee_pending.pop(tgt, None) if mine else None
                if mp and time.time() - mp[0] < 1.0:
                    heavy = mp[1]
                    rep.timings.setdefault("melee_hp_left", []).append(["heavy" if heavy else "light", round(hp, 1)])
                    if heavy and hp > 0:
                        rep.problem(f"a heavy knife hit left the bot at {hp:.0f} HP (should kill)")
                    if not heavy and hp <= 0:
                        rep.problem("a light knife hit killed a full-health bot")
                with self.lock:
                    if tgt in self.bots:
                        self.bots[tgt]["hp"] = hp
        elif op == 0xAE and len(p) >= 20:
            killer, victim = struct.unpack_from("<II", p, 2)
            kind = struct.unpack_from("<H", p, 18)[0]
            if killer == self.entity and victim != self.entity:
                fh = self.first_hit.pop(victim, None)
                if fh:
                    self.ttk.append([round(time.time() - fh[0], 2), fh[1]])
                self.kills += 1
                rep.count("kills")
                rep.count("kill_kind_%#x" % kind)
                if self.last_hp.get(victim, 0.0) != 0.0:
                    rep.problem(f"the killing hit showed HP {self.last_hp.get(victim)} (official: 0)")
            if victim == self.entity:
                self.deaths += 1
                if self.hit_on_me:
                    self.ttd.append([round(time.time() - self.hit_on_me[0], 2), self.hit_on_me[1]])
                rep.timings.setdefault("deaths_detail", []).append(
                    {"kill": p[:24].hex(), "kind": "%#x" % kind, "killer": killer,
                     "hits": (self.hit_on_me or [0, 0, []])[2][-8:]})
                self.hit_on_me = None
                rep.count("deaths")
                self.alive = False
                self.died_at = time.time()
                self.respawn_sent = None
                rep.step("died")
            with self.lock:
                if victim in self.bots:
                    self.bots[victim]["dead"] = True
                self.killed.add(victim)
        elif op == 0xB9 and len(p) >= 10:
            # ChangeHP: bots also hurt each other (no bf to us), keep their HP right
            ent = struct.unpack_from("<I", p, 1)[0]
            if ent != self.entity:
                self.last_hp[ent] = struct.unpack_from("<f", p, 6)[0]
        elif op == 0xCD and len(p) >= 13:
            rep.count("reward_popups")
        elif op == 0xBA and len(p) >= 9:
            ent, ms = struct.unpack_from("<II", p, 1)
            with self.lock:
                self.protected[ent] = time.time() + ms / 1000.0
            if ent == self.entity and ms == 0:
                self.protect_cancelled = True
                rep.count("protection_cancelled")
        elif (op == 0x8D and len(p) >= 6) or (op == 0xBC and len(p) >= 5):
            # bc: back in another class ("respawn_class_bc", the original's rule); its entity is one byte earlier
            at = 2 if op == 0x8D else 1
            new = struct.unpack_from("<I", p, at)[0]
            if self.respawn_sent:
                rep.timings.setdefault("respawn_ms", []).append(round((time.time() - self.respawn_sent) * 1000))
            elif self.died_at:
                # back before we asked (GunGame: the server respawns at 1 s by itself)
                rep.timings.setdefault("respawn_auto_ms", []).append(round((time.time() - self.died_at) * 1000))
            self.old_entities.add(self.entity)
            self.entity = new
            pos = block_pos(p, 6 if op == 0x8D else 8)      # (bc: three more bytes before the loadout block)
            if pos:
                self.pos = pos
            self.alive = True
            self.respawn_sent = None
            self.fired_since_spawn = False
            self.first_hit.clear()
            self.killed.clear()             # a new round (Search and Destroy) or our respawn
            self.protect_cancelled = False
            rep.step(f"respawned as {new:#x} at {pos}")
            self.game.send(bytes.fromhex("85001404000000"))
            self.game.send(b"\x93")
            self.game.send(b"\xf3" + struct.pack("<I", new) + b"\x14\x00")
        elif op == 0xB1 and len(p) > 20:
            kind = {0: "weapon", 6: "killdrop"}.get(p[1])
            if kind:
                try:
                    if p[1] == 6:
                        obj = struct.unpack_from("<I", p, 14)[0]
                    else:
                        o = 2 + 12
                        has = p[o]
                        o += 1
                        if has == 1:
                            for _ in range(5):
                                o += 2 if struct.unpack_from("<H", p, o)[0] == 0xFFFF else 12
                        obj = struct.unpack_from("<I", p, o)[0]
                    self.drops[obj] = [kind, time.time(), None]
                except struct.error:
                    pass
        elif op == 0xB4 and len(p) >= 9:
            who, obj = struct.unpack_from("<II", p, 1)
            d = self.drops.get(obj)
            if d and d[2] is not None:
                self.drops.pop(obj, None)
                if who == self.entity:
                    rep.count(f"pickups_ok_{d[0]}")
                else:
                    rep.count(f"pickups_wrong_entity_{d[0]}")
                    rep.problem(f"a pickup was answered for entity {who:#x}, we are {self.entity:#x}")
        elif op == 0x92 and len(p) >= 10 and p[1] == 1:
            old, new = struct.unpack_from("<II", p, 2)
            if old == self.entity:
                rep.step(f"class change: entity {old:#x} -> {new:#x}")
                self.old_entities.add(old)
                self.entity = new
                self.game.send(bytes.fromhex("85001404000000"))
                self.game.send(b"\xf3" + struct.pack("<I", new) + b"\x14\x00")
        elif op == 0x51:
            rep.step("the match finished")
            rep.timings.setdefault("finished_after_s", round(time.time() - rep.t0, 1))
            self.finished_at = time.time()

            def ask_results():
                # as the game: FinishGameResult e1 on the lobby link
                chan = getattr(self, "chan", None)
                if chan is None:
                    return
                time.sleep(0.5)
                try:
                    chan.send(b"\xe1")
                except OSError:
                    return
                res = chan.wait(0xE1, 8)
                if res is None:
                    rep.problem("no results (e1) after the match")
                else:
                    rep.step(f"results: e1, {len(res)} bytes")
                    rep.timings["results_bytes"] = len(res)
            threading.Thread(target=ask_results, daemon=True).start()

    def finish(self):
        rep = self.rep
        try:
            self.game.send(b"\x83")
        except OSError:
            pass
        time.sleep(1.0)
        self.udp.stop = True
        c = rep.counts
        if not c.get("c7_in"):
            rep.problem("no movement states (C7) received")
        bs, mv = c.get("bot_states", 0), c.get("bot_states_moving", 0)
        rep.timings["bots_moving_share"] = round(mv / bs, 2) if bs else None
        if c.get("hits_sent") and not c.get("hits_answered"):
            rep.problem("no hit was answered (bf)")
        if self.hit_lat:
            s = sorted(self.hit_lat)
            rep.timings["hit_reply_ms_p50_p90"] = [round(s[len(s) // 2]), round(s[int(len(s) * 0.9)])]
            if s[int(len(s) * 0.9)] > 100:
                rep.problem(f"the server took {round(s[int(len(s) * 0.9)])} ms to answer 1 hit in 10 (same machine: should be a few ms)")
        stale = sum(len(v) for v in self.pending_hits.values())
        unanswered = c.get("hits_unanswered", 0) + stale
        if c.get("hits_sent") and unanswered > 0.1 * c["hits_sent"]:
            rep.problem(f"{unanswered} of {c['hits_sent']} hits on live, unprotected bots got no answer")
        if c.get("kills") and not c.get("reward_popups"):
            rep.problem("kills but no reward popup (cd)")
        rep.timings["our_kills_seconds_hits"] = self.ttk
        rep.timings["our_deaths_seconds_hits"] = self.ttd
        dsp = c.get("bot_states_displaced", 0)
        rep.timings["bots_displaced_share"] = round(dsp / bs, 2) if bs else None
        if bs and dsp / bs < 0.4:
            rep.problem(f"bots moved in only {dsp / bs:.0%} of their states")
        for kind in ("weapon", "killdrop"):
            if c.get(f"pickups_sent_{kind}") and not c.get(f"pickups_ok_{kind}"):
                rep.problem(f"no {kind} pickup worked ({c.get(f'pickups_sent_{kind}')} tried)")
        if rep.timings.get("map") and self.rep.steps and c.get("states_out", 0) > 30 * 40 \
                and not c.get("enemy_shots_seen"):
            rep.problem("the bots never fired")
        if self.deaths and not rep.timings.get("respawn_ms") and not rep.timings.get("respawn_auto_ms") \
                and self.args.mode not in ROUND_MODES:
            rep.problem("died but never respawned")


def main():
    global LANES_HOST, USERNAME, HANDLE
    ap = argparse.ArgumentParser()
    ap.add_argument("--server", default="server")
    ap.add_argument("--data", default="data")
    ap.add_argument("--state", default="probe-state")
    ap.add_argument("--out", required=True)
    ap.add_argument("--seconds", type=float, default=90)
    ap.add_argument("--mode", type=int, default=1, help="Quick Play mode (1 TDM, 2 FFA, 5 SND, 14 SCP, 53 CTF)")
    ap.add_argument("--hit-rate", type=float, default=0.25, help="share of shots that hit")
    ap.add_argument("--no-walk", dest="walk", action="store_false", help="stand at the spawn")
    ap.add_argument("--afk", action="store_true",
                    help="stand still all match: no moving, turning, shooting or pickups (the AFK kick)")
    ap.add_argument("--user", default=None, help="test account name (several probes at once: one each)")
    ap.add_argument("--handle", default=None, help="its in-game name")
    ap.add_argument("--lanes-host", default=HOST,
                    help="the game server to play on (another one than the main server); signing in stays here")
    ap.add_argument("--lanes-ports", default="",
                    help="primary,channel,udp of that server when not the usual ones "
                         "(the test server on this machine)")
    args = ap.parse_args()
    if args.afk:
        args.walk = False
    LANES_HOST = args.lanes_host
    own = settings_account(args.data)
    USERNAME = args.user or own or USERNAME
    HANDLE = args.handle or args.user or own or HANDLE
    if args.lanes_ports:
        primary, channel, udp = (int(x) for x in args.lanes_ports.split(","))
        PORTS.update(primary=primary, channel=channel, udp=udp)
    sys.path.insert(0, args.server)
    os.makedirs(args.state, exist_ok=True)
    doc = Probe(args).run()
    tmp = args.out + ".tmp"
    with open(tmp, "w") as fh:
        json.dump(doc, fh, indent=1)
    os.replace(tmp, args.out)
    print(json.dumps({"ok": doc["ok"], "problems": doc["problems"]}))


if __name__ == "__main__":
    main()
