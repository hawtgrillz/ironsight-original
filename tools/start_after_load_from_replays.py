# SPDX-License-Identifier: AGPL-3.0-only
"""How long after the last game had loaded did the official servers start a match?

    python3 tools/start_after_load_from_replays.py <folder with .rep> ...

Per recording that saw its opening: the time from the last "loaded" (f3 <entity> 48, the recorder's own or one passed on by the server)
to the start (the first 3b 09), and whether somebody was still loading at that moment (f3 <entity> 14 begins a game's loading). Dec 22, 72 openings: no
fixed pause. 0 to 10 s, median 2.0 s (2.5 s where nobody was loading), and somebody was still loading at 33 of the starts:
the server waited up to about 15 s for more players, not for the last load."""
import glob, hashlib, os, statistics as st, struct, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import protocol_diff as P  # noqa: E402
import repindex as R  # noqa: E402
seen, rows, skipped = set(), [], {}
for p in sorted({f for d in sys.argv[1:] for f in glob.glob(d + "/**/*.rep", recursive=True)}):
    raw = open(p, "rb").read(); h = hashlib.sha1(raw).digest()
    if h in seen: continue
    seen.add(h)
    def skip(why): skipped[why] = skipped.get(why, 0) + 1
    if (R.recorded(raw) or "") > R.OFFICIAL_UNTIL: skip("after the official servers closed"); continue
    try: recs = P.rep_records(p)
    except Exception: skip("unreadable"); continue
    ev = [(t, "S" if k == 0 else "C", b) for k, t, b in recs if b and k in (0, 2)]
    start = next((t for t, s, b in ev if s == "S" and b[:2] == b"\x3b\x09"), None)
    if start is None: skip("no start in it"); continue
    enter = next((t for t, s, b in ev if s == "S" and b[:2] == b"\x3b\x07"), None)
    # a game's loading: f3 <entity> 14 (begins), then 48 (done); a 48 without its 14 is only "idle again"
    began, done, own = {}, {}, None
    for t, s, b in ev:
        if b[0] == 0xF3 and len(b) >= 7:
            e = struct.unpack_from("<I", b, 1)[0]
            if b[5] == 0x14: began.setdefault(e, t)
            elif b[5] == 0x48 and e in began and e not in done:
                done[e] = t
                if s == "C" and own is None: own = t
    before = [t for t in done.values() if t <= start]
    if own is None or own > start: skip("the recorder came in after the start"); continue
    last = max(before)
    loading = [e for e, t in began.items() if t <= start and done.get(e, 1 << 60) > start]
    soon = [e for e, t in began.items() if start < t <= start + 15000]            # expected, or the next to join
    live = next((t for t, s, b in ev if s == "S" and b[:2] == b"\x3b\x0a" and t >= start), None)
    rows.append((start - last, len(before), len(loading), start - own, os.path.basename(p), None if live is None else live - start, enter is not None and start - enter, sorted(round((t-start)/1000,1) for t in began.values() if t>start-20000)[-0:] and min([ (t-start)/1000 for e,t in began.items() if t>start] or [99])))
def show(name, v):
    v = sorted(v)
    if v: q = lambda f: v[min(len(v) - 1, int(f * len(v)))] / 1000; print(f"{name}: {len(v)} matches, median {st.median(v)/1000:.2f} s, middle half {q(.25):.2f} to {q(.75):.2f}, least {v[0]/1000:.2f}, most {v[-1]/1000:.2f}")
print(len(seen), "recordings, left out:", skipped)
show("all openings", [r[0] for r in rows]); show("nobody loading at the start", [r[0] for r in rows if not r[2]]); show("somebody still loading at the start", [r[0] for r in rows if r[2]])
show("the recorder's own load to the start", [r[3] for r in rows]); show("start to live (3b 0a)", [r[5] for r in rows if r[5] is not None])
full = sorted(r[0] for r in rows if not r[2]); print("nobody loading, by 0.25 s:", {f"{k*.25:.2f}": sum(1 for x in full if int(x/250) == k) for k in range(0, 40) if sum(1 for x in full if int(x/250) == k)})
print("players loaded in those:", sorted(r[1] for r in rows if not r[2]))
for r in sorted(rows):
    if not r[2]: print("  ", r[4], f"{r[0]/1000:.2f} s, {r[1]} players; own EnterGame {r[6]/1000 if r[6] else -1:.1f} s before; next game begins to load {r[7]:.1f} s after")
