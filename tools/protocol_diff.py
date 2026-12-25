#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-only
"""Compare the official server's behaviour (replays) with ours (event logs).

    python3 tools/protocol_diff.py --replays DIR [DIR ...] --ours EVENTS.jsonl[.gz] ... --out report.md

Both sources become per-match message streams seen from one player:
    (t ms, "S" server->client | "C" client->server, opcode, payload)

  official  .rep files (the game's own recordings: kind 0 = received,
            kind 2 = sent; t = ms since the recording started)
  ours      events.jsonl from the server: tcp_sent / udp_sent (S),
            tcp_frame / udp_datagram (C), per launch id. UDP payloads are
            unwrapped to the inner message. Full UDP needs
            "udp_log_every": 1 in match_settings.json (default logs 1 in 30).

A match runs from the client's EnterGame (77) to its LeaveGame (83).

Sections of the report:
  1 message rates per opcode (per second, in matches)
  2 message lengths per opcode
  3 what follows an anchor (hit 90, kill ae, respawn request 8d, melee 91,
    static hit 9d, pickup b3): which server messages come within the window,
    how often and how soon
  4 movement states (C7): entries per message, stamp step per entity, clock
    offset against the player's own clock, own-echo share, dead-body states
  5 match opening: the first server messages after EnterGame
Every row where ours and the official differ a lot is marked with !!.
"""
from __future__ import annotations

import argparse
import glob
import gzip
import hashlib
import json
import os
import statistics
import struct
import sys
from collections import Counter, defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
OPNAMES = {}
try:
    with open(os.path.join(HERE, "..", "sightline_dev", "opnames.json"), encoding="utf-8") as _fh:
        OPNAMES = {int(k): v for k, v in json.load(_fh).items()}
except (OSError, ValueError):
    pass

STATE_BLOCKS = ((0x02, 25), (0x20, 12), (0x04, 15), (0x08, 12))


def opname(op: int) -> str:
    return f"{op:02x} {OPNAMES.get(op, '?')}"


# ---------------------------------------------------------------- loading
def rep_records(path: str):
    """.rep -> [(kind, t ms, payload)]. The record stream is found as the
    first offset whose u8 kind, u32 time, u16 length chain runs to the end
    of the file (the header before it holds the map and mode, and in the
    newer recordings a large block of other data). Times are milliseconds
    since the recording started; a few records near the start carry
    unrelated large values and get the previous time.

    The 2021 recordings (header version 15 and 16, u32 at offset 4; newer
    ones are 23) have no kind byte: u32 time, u16 length, payload, and hold
    only what the server sent, so every record comes back as kind 0
    (OLD_FORMAT; 33 files in the collection, Nov 7)."""
    with open(path, "rb") as fh:
        d = fh.read()
    if is_old_format(d):
        start = _indexed("start", path)
        if start is None:
            start = find_old_start(d)
        return [] if start is None else _old_records_from(d, start)
    start = _indexed("start", path)
    if start is not None:
        return _records_from(d, start)

    def run(s):
        j = s
        c = 0
        while j + 7 <= len(d):
            k, _t, n = struct.unpack_from("<BIH", d, j)
            if n == 0 or n > 8192 or j + 7 + n > len(d) or k > 4:
                break
            j += 7 + n
            c += 1
        return c, j

    start = None
    s = 0x40
    while s < len(d):
        c, j = run(s)
        if c > 200 and j >= len(d) - 16:
            start = s
            break
        s += 1
    if start is None:
        return []
    return _records_from(d, start)


OLD_FORMAT = 20        # header versions below this: the 2021 record layout


def is_old_format(d: bytes) -> bool:
    return len(d) >= 8 and d[:4] == b"REPL" and struct.unpack_from("<I", d, 4)[0] < OLD_FORMAT


def find_old_start(d: bytes):
    """The first offset whose u32 time, u16 length chain (2021 recordings)
    runs to the end of the file."""
    def run(s):
        j, c = s, 0
        while j + 6 <= len(d):
            _t, n = struct.unpack_from("<IH", d, j)
            if n == 0 or n > 8192 or j + 6 + n > len(d):
                break
            j += 6 + n
            c += 1
        return c, j
    s = 0x40
    while s < len(d):
        c, j = run(s)
        if c > 200 and j >= len(d) - 16:
            return s
        s += 1
    return None


def _old_records_from(d: bytes, start: int):
    out, j, last = [], start, 0
    while j + 6 <= len(d):
        t, n = struct.unpack_from("<IH", d, j)
        if t > last + 600000 or t < last - 600000:
            t = last
        last = t
        out.append((0, t, d[j + 6:j + 6 + n]))
        j += 6 + n
    return out


def _records_from(d: bytes, start: int):
    out, j, last = [], start, 0
    while j + 7 <= len(d):
        k, t, n = struct.unpack_from("<BIH", d, j)
        if t > last + 600000 or t < last - 600000:
            t = last
        last = t
        out.append((k, t, d[j + 7:j + 7 + n]))
        j += 7 + n
    return out


def _indexed(field: str, path: str):
    """A field from tools/repindex.py's index when it still matches the file
    (the record stream's start offset, the sha1), else None."""
    try:
        import repindex
    except ImportError:
        sys.path.insert(0, HERE)
        try:
            import repindex
        except ImportError:
            return None
    e = repindex.entry(path)
    return None if e is None else e.get(field)


def official_matches(paths):
    """Each .rep is one player's view; split it at EnterGame/LeaveGame."""
    seen = set()
    for path in paths:
        digest = _indexed("sha1", path)
        if digest is not None:
            if digest in seen:
                continue
            seen.add(digest)
        try:
            raw = open(path, "rb").read()
        except OSError:
            continue
        if digest is None:
            digest = hashlib.sha1(raw).hexdigest()
            if digest in seen:
                continue
            seen.add(digest)
        recs = rep_records(path)
        if not recs:
            continue
        stream = [(t, "S" if k == 0 else "C", p[0], p) for k, t, p in recs if p and k in (0, 2)]
        # one recording is one match (it starts at the match server's
        # EnterGame reply; the client's own 77 isn't in it)
        mode = None
        try:
            ml = struct.unpack_from("<I", raw, 24)[0]
            mode = struct.unpack_from("<I", raw, 28 + ml)[0]
        except struct.error:
            pass
        if len(stream) > 100:
            yield {"label": os.path.basename(path), "start": stream[0][0], "msgs": stream, "mode": mode}


def _unwrap_udp(h: bytes):
    """Server/client datagram payload -> inner message (or None)."""
    if len(h) < 15:
        return None
    n = struct.unpack_from("<H", h, 12)[0]
    inner = h[14:14 + n]
    return inner or None


def our_matches(paths):
    streams = defaultdict(list)
    for path in paths:
        opener = gzip.open if path.endswith(".gz") else open
        with opener(path, "rt", errors="replace") as fh:
            for line in fh:
                try:
                    e = json.loads(line)
                except ValueError:
                    continue
                ev = e.get("ev")
                launch = e.get("launch")
                if not launch or ev not in ("tcp_sent", "udp_sent", "tcp_frame", "udp_datagram"):
                    continue
                try:
                    h = bytes.fromhex(e.get("hex", ""))
                except ValueError:
                    continue
                if ev.startswith("udp"):
                    h = _unwrap_udp(h)
                if not h:
                    continue
                if ev == "tcp_frame" and e.get("lane") == "channel":
                    continue          # lobby lane: not part of the match stream
                if ev == "tcp_sent" and e.get("lane") == "channel":
                    continue
                d = "S" if ev in ("tcp_sent", "udp_sent") else "C"
                streams[launch].append((int(e["t"] * 1000), d, h[0], h))
    for launch, stream in streams.items():
        stream.sort(key=lambda m: m[0])
        yield from split_matches(stream, "ours:" + launch)


def _mode_of(msgs):
    for t, d, op, p in msgs[:400]:
        if d == "S" and op == 0x77 and len(p) > 11:
            return p[11]
    return None


def split_matches(stream, label):
    cur, start = None, None
    for m in stream:
        t, d, op, p = m
        if d == "C" and op == 0x77:
            if cur and len(cur) > 50:
                yield {"label": label, "start": start, "msgs": cur, "mode": _mode_of(cur)}
            cur, start = [], t
        if cur is not None:
            cur.append(m)
            if d == "C" and op == 0x83:
                if len(cur) > 50:
                    yield {"label": label, "start": start, "msgs": cur, "mode": _mode_of(cur)}
                cur = None
    if cur and len(cur) > 50:
        yield {"label": label, "start": start, "msgs": cur, "mode": _mode_of(cur)}


# ---------------------------------------------------------------- analyses
def own_entity(match):
    for t, d, op, p in match["msgs"]:
        if d == "C" and op == 0x84 and len(p) >= 7:
            return struct.unpack_from("<I", p, 3)[0]
    return None


def c7_entries(p: bytes):
    """C7 payload -> [(flags, entity, stamp, entry bytes)]."""
    out, o = [], 1
    while o + 6 <= len(p):
        fl = p[o]
        ent = struct.unpack_from("<I", p, o + 1)[0]
        ln = 6
        for bit, size in STATE_BLOCKS:
            if fl & bit:
                ln += size
        if o + ln > len(p):
            break
        out.append((fl, ent, p[o + 5], p[o:o + ln]))
        o += ln
    return out


def own_clock_of(p: bytes):
    """Game clock in the client's 84 own entry (first entry, 0x02 block)."""
    if len(p) < 32 or p[2] & 0x02 == 0:
        return None
    # 84: u8 seq, u8 flags, u32 entity, 25-byte block; clock at block +21
    return struct.unpack_from("<I", p, 7 + 21)[0]


def analyse(matches):
    r = {
        "matches": 0, "seconds": 0.0,
        "rate": Counter(), "lens": defaultdict(list),
        "anchors": defaultdict(lambda: {"n": 0, "follow": Counter(), "delay": defaultdict(list)}),
        "c7": {"msgs": 0, "entries": [], "own_share": [], "step": defaultdict(Counter),
               "clock_off": defaultdict(list), "dead_states": 0, "after_kill": []},
        "opening": Counter(), "ping_gap": [],
    }
    windows = {0x90: 400, 0x91: 400, 0xAE: 3500, 0x8D: 1500, 0x9D: 400, 0xB3: 400, 0x9B: 4000}
    for m in matches:
        msgs = m["msgs"]
        if len(msgs) < 100:
            continue
        r["matches"] += 1
        dur = (msgs[-1][0] - msgs[0][0]) / 1000.0
        r["seconds"] += max(dur, 1.0)
        own = own_entity(m)
        own_clock = None
        last_stamp = {}
        last_ping = None
        opened = 0
        for i, (t, d, op, p) in enumerate(msgs):
            if d == "S" and op == 0x8D and len(p) >= 6:
                own = struct.unpack_from("<I", p, 2)[0]     # a respawn: the player's new entity
            r["rate"][(d, op)] += 1
            if len(r["lens"][(d, op)]) < 4000:
                r["lens"][(d, op)].append(len(p))
            if d == "S" and opened < 40 and i > 0:
                r["opening"][(opened, op)] += 1
                opened += 1
            if d == "C" and op == 0x84:
                c = own_clock_of(p)
                if c is not None:
                    own_clock = (t, c)
            if d == "S" and op == 0xAB:
                if last_ping is not None:
                    r["ping_gap"].append(t - last_ping)
                last_ping = t
            if d == "S" and op == 0xC7:
                ents = c7_entries(p)
                c7 = r["c7"]
                c7["msgs"] += 1
                c7["entries"].append(len(ents))
                c7["own_share"].append(sum(1 for e in ents if e[1] == own) / max(len(ents), 1))
                for fl, ent, st, entry in ents:
                    kind = "own" if ent == own else "other"
                    if ent in last_stamp:
                        c7["step"][kind][(st - last_stamp[ent]) % 256] += 1
                    last_stamp[ent] = st
                    if fl & 0x02 and len(entry) >= 31 and own_clock is not None:
                        now_own = own_clock[1] + (t - own_clock[0])
                        c7["clock_off"][kind].append(struct.unpack_from("<I", entry, 27)[0] - now_own)
                    if fl & 0x02 and len(entry) >= 11:
                        mf = struct.unpack_from("<I", entry, 7)[0]
                        if mf & 0xFF000000 and mf & 0x0300 == 0x0300:
                            c7["dead_states"] += 1
            if op in windows and ((d == "C" and op in (0x90, 0x91, 0x8D, 0x9D, 0xB3, 0x9B))
                                  or (d == "S" and op == 0xAE)):
                a = r["anchors"][(d, op)]
                a["n"] += 1
                seen = set()
                for t2, d2, op2, p2 in msgs[i + 1:i + 400]:
                    if t2 - t > windows[op]:
                        break
                    if d2 != "S":
                        continue
                    if op == 0xAE and op2 == 0xC7:
                        # does the victim's body keep sending states?
                        victim = struct.unpack_from("<I", p, 6)[0] if len(p) >= 10 else None
                        if any(e[1] == victim for e in c7_entries(p2)):
                            op2 = 0x1C7   # pseudo-op: C7 about the victim
                    if op2 not in seen:
                        seen.add(op2)
                        a["follow"][op2] += 1
                        a["delay"][op2].append(t2 - t)
    return r


# ---------------------------------------------------------------- report
def pct(v, q):
    if not v:
        return None
    v = sorted(v)
    return v[min(len(v) - 1, int(len(v) * q))]


def fmt(x):
    return "-" if x is None else (f"{x:.1f}" if isinstance(x, float) else str(x))


def report(off, ours) -> str:
    out = []
    w = out.append
    w("# Protocol comparison: official replays vs our server\n")
    w(f"Official: {off['matches']} matches, {off['seconds'] / 60:.0f} min.  "
      f"Ours: {ours['matches']} matches, {ours['seconds'] / 60:.0f} min.\n")
    w("Rows marked !! differ a lot (rate x2 or more, missing, or a much later reply).\n")

    w("\n## 1. Message rates in a match (per second, per player)\n")
    w("| dir | message | official | ours | |\n|---|---|---|---|---|")
    keys = set(off["rate"]) | set(ours["rate"])
    rows = []
    for k in keys:
        a = off["rate"][k] / max(off["seconds"], 1)
        b = ours["rate"][k] / max(ours["seconds"], 1)
        if a < 0.02 and b < 0.02:
            continue
        flag = "!!" if (a == 0 or b == 0 or max(a, b) / max(min(a, b), 1e-6) >= 2) and max(a, b) >= 0.05 else ""
        rows.append((-(a + b), k, a, b, flag))
    for _s, (d, op), a, b, flag in sorted(rows):
        w(f"| {d} | {opname(op)} | {a:.2f} | {b:.2f} | {flag} |")

    w("\n## 2. Message lengths (bytes: min / median / max)\n")
    w("| dir | message | official | ours | |\n|---|---|---|---|---|")
    for k in sorted(set(off["lens"]) & set(ours["lens"]), key=lambda k: (k[0], k[1])):
        a, b = off["lens"][k], ours["lens"][k]
        if len(a) < 3 or len(b) < 3:
            continue
        ta = (min(a), int(statistics.median(a)), max(a))
        tb = (min(b), int(statistics.median(b)), max(b))
        flag = "!!" if ta[1] != tb[1] and k[1] not in (0xC7, 0xCE, 0x84) else ""
        w(f"| {k[0]} | {opname(k[1])} | {ta[0]}/{ta[1]}/{ta[2]} | {tb[0]}/{tb[1]}/{tb[2]} | {flag} |")

    w("\n## 3. What the server sends after an event (share of events, median delay ms)\n")
    names = {(("C", 0x90)): "client hit 90", ("C", 0x91): "client melee 91", ("S", 0xAE): "kill ae",
             ("C", 0x8D): "respawn request 8d", ("C", 0x9D): "static hit 9d", ("C", 0xB3): "pickup b3",
             ("C", 0x9B): "grenade 9b"}
    for key, title in names.items():
        a, b = off["anchors"].get(key), ours["anchors"].get(key)
        na, nb = (a or {}).get("n", 0), (b or {}).get("n", 0)
        w(f"\n### {title}: official {na} events, ours {nb}\n")
        if not na and not nb:
            continue
        w("| reply | official share | official delay | ours share | ours delay | |\n|---|---|---|---|---|---|")
        ops = set((a or {}).get("follow", {})) | set((b or {}).get("follow", {}))
        rows = []
        for op in ops:
            sa = a["follow"][op] / na if na else 0
            sb = b["follow"][op] / nb if nb else 0
            if sa < 0.15 and sb < 0.15:
                continue
            da = pct(a["delay"][op], 0.5) if na else None
            db = pct(b["delay"][op], 0.5) if nb else None
            flag = ""
            if na >= 3 and nb >= 3 and (abs(sa - sb) >= 0.5 or (da is not None and db is not None and db > da * 2 + 50)):
                flag = "!!"
            name = "C7 about the victim" if op == 0x1C7 else opname(op)
            rows.append((-(sa + sb), name, sa, da, sb, db, flag))
        for _s, name, sa, da, sb, db, flag in sorted(rows):
            w(f"| {name} | {sa:.0%} | {fmt(da)} | {sb:.0%} | {fmt(db)} | {flag} |")

    w("\n## 4. Movement states (C7)\n")
    for label, r in (("official", off), ("ours", ours)):
        c7 = r["c7"]
        w(f"\n**{label}**: {c7['msgs']} C7, entries per C7 median {fmt(pct(c7['entries'], .5))}, "
          f"own-echo share median {fmt(pct(c7['own_share'], .5))}, dead-body states {c7['dead_states']}")
        for kind in ("own", "other"):
            st = c7["step"][kind]
            top = ", ".join(f"{k}:{v}" for k, v in st.most_common(5))
            co = c7["clock_off"][kind]
            w(f"- {kind}: stamp steps {top or '-'}; clock vs own clock p10/p50/p90 "
              f"{fmt(pct(co, .1))} / {fmt(pct(co, .5))} / {fmt(pct(co, .9))} ms")
    w("\nPingtime (ab) gap ms p50: official " + fmt(pct(off["ping_gap"], .5)) + ", ours " + fmt(pct(ours["ping_gap"], .5)))

    w("\n## 5. Match opening: server messages in order (most common opcode at each position)\n")
    w("| # | official | ours |\n|---|---|---|")
    for pos in range(40):
        a = Counter({op: n for (p, op), n in off["opening"].items() if p == pos}).most_common(1)
        b = Counter({op: n for (p, op), n in ours["opening"].items() if p == pos}).most_common(1)
        if not a and not b:
            continue
        w(f"| {pos} | {opname(a[0][0]) if a else '-'} | {opname(b[0][0]) if b else '-'} |")
    return "\n".join(out) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--replays", nargs="+", required=True, help=".rep files or folders")
    ap.add_argument("--ours", nargs="+", required=True, help="events.jsonl(.gz) exports")
    ap.add_argument("--out", default="protocol_diff.md")
    ap.add_argument("--mode", type=int, action="append",
                    help="only matches of these game modes (1 = Team Deathmatch); repeatable")
    args = ap.parse_args()
    reps = []
    for p in args.replays:
        reps += sorted(glob.glob(os.path.join(p, "**", "*.rep"), recursive=True)) if os.path.isdir(p) else [p]
    keep = (lambda m: m.get("mode") in args.mode) if args.mode else (lambda m: True)
    off = analyse(m for m in official_matches(reps) if keep(m))
    ours = analyse(m for m in our_matches(args.ours) if keep(m))
    text = report(off, ours)
    with open(args.out, "w", encoding="utf-8") as fh:
        fh.write(text)
    print(f"official {off['matches']} matches, ours {ours['matches']} matches -> {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
