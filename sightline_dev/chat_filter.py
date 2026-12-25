# SPDX-License-Identifier: AGPL-3.0-only
"""Racial slur filter and strike ladder for in-game chat and the Discord server (Nov 21): warn, 1 h
mute, 24 h mute with a flag to the admins; strikes clear after 30 days.

  find(text) -> the slur found (its normalized form) or None
  Strikes(path).record(key) -> (strikes in the last 30 days, action "warn" | "mute", mute seconds, flag)

Swearing is left alone: only racial and ethnic slurs are listed (chat_filter_words.json, editable; match setting
"chat_filter_extra_words" adds more). Matching is done on a normalized copy of the text: lower case, accents and
look-alike letters folded, digits and symbols read as the letters they stand in for, letters spaced or dotted
apart joined again, repeated letters allowed. Listed words only count as whole words (with a plural), so words
that merely contain one (raccoon, spice, think) stay fine; "phrases" and "inside" patterns are looked for in the
message's letters run together (the n-word family needs its double g there, so Niger and Nigeria stay fine).
Some listed words are everyday words in another language ("Buenas tardes" got a player warned on Dec 21; "trop tard",
Filipino "paki", Danish "fag"): "allow" holds the ones that are never meant as a slur, "ok_with" the ones that are fine
beside a word of that language ({"tard": ["plus", "trop", ...]}). Checked against the 40,000 commonest words of 27
languages.
"""
from __future__ import annotations

import json
import os
import re
import threading
import time
import unicodedata

WORDS_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "chat_filter_words.json")

STRIKE_DAYS = 30
MUTE_SECOND = 3600            # the 2nd strike within STRIKE_DAYS
MUTE_THIRD = 24 * 3600        # the 3rd and every later one (and the moderators are told)

# look-alike letters (Cyrillic, Greek) and the symbols people type for letters
_FOLD = str.maketrans({
    "а": "a", "е": "e", "о": "o", "р": "p", "с": "c", "у": "y", "х": "x", "і": "i", "ј": "j", "к": "k", "м": "m",
    "н": "h", "т": "t", "в": "b", "ı": "i", "ɡ": "g", "α": "a", "ε": "e", "ο": "o", "ι": "i", "κ": "k", "ν": "v",
    "0": "o", "1": "i", "!": "i", "|": "i", "3": "e", "4": "a", "@": "a", "5": "s", "$": "s", "7": "t", "9": "g",
    "6": "g", "8": "b", "+": "t", "€": "e", "£": "l",
})

_cache: dict = {}


def _rx(word: str, whole: bool) -> re.Pattern | None:
    """A listed word as a pattern: each letter may repeat (niiigga); a whole word may take a plural (s, es, z)."""
    w = re.sub(r"[^a-z]", "", _fold(word))
    if not w:
        return None
    body = "".join(re.escape(ch) + "+" for ch in w)
    return re.compile(r"(?:%s)(?:e?s|z)?" % body if whole else body)


def _load(extra=()) -> dict:
    key = tuple(sorted(str(w).lower() for w in extra or ()))
    try:
        mtime = os.path.getmtime(WORDS_PATH)
    except OSError:
        mtime = 0.0
    got = _cache.get(key)
    if got is not None and got[0] == mtime:
        return got[1]
    try:
        with open(WORDS_PATH, encoding="utf-8") as fh:
            doc = json.load(fh)
    except (OSError, ValueError):
        doc = {}
    words = [r for r in (_rx(w, True) for w in list(doc.get("words", [])) + list(key)) if r is not None]
    phrases = [r for r in (_rx(p, False) for p in doc.get("phrases", [])) if r is not None]
    inside = [re.compile(p) for p in doc.get("inside", [])]
    allow = {re.sub(r"[^a-z]", "", _fold(w)) for w in doc.get("allow", [])}
    ok_with = {re.sub(r"[^a-z]", "", _fold(w)): {re.sub(r"[^a-z]", "", _fold(o)) for o in others}
               for w, others in (doc.get("ok_with") or {}).items()}
    rules = {"words": words, "phrases": phrases, "inside": inside, "allow": allow, "ok_with": ok_with}
    _cache[key] = (mtime, rules)
    return rules


def _fold(text: str) -> str:
    t = unicodedata.normalize("NFKD", str(text))
    t = "".join(ch for ch in t if not unicodedata.combining(ch))
    return t.lower().translate(_FOLD)


def _tokens(text: str) -> list[str]:
    """The words of the text (folded), with runs of single letters joined (n i g g a, n.i.g.g.a, n_i-g)."""
    raw = re.findall(r"[a-z]+", _fold(text))
    out, run = [], []
    for w in raw:
        if len(w) == 1:
            run.append(w)
            continue
        if len(run) >= 3:
            out.append("".join(run))
        else:
            out.extend(run)
        run = []
        out.append(w)
    if len(run) >= 3:
        out.append("".join(run))
    else:
        out.extend(run)
    return out


def find(text: str, extra=()) -> str | None:
    """The first racial slur in the text (as written there, folded), or None."""
    if not text:
        return None
    rules = _load(extra)
    toks = [t for t in _tokens(text) if t not in rules["allow"]]
    said = set(toks)
    toks = [t for t in toks if not (rules["ok_with"].get(t, frozenset()) & said)]
    for t in toks:
        for rx in rules["words"]:
            if rx.fullmatch(t):
                return t
    run = "".join(toks)
    for rx in list(rules["phrases"]) + list(rules["inside"]):
        m = rx.search(run)
        if m:
            return m.group(0)
    return None


class Strikes:
    """Strikes per offender ("acct:<id>", "discord:<id>"), kept in a JSON file: times of the strikes and the end of
    a mute. A strike older than STRIKE_DAYS no longer counts."""

    def __init__(self, path: str):
        self.path = path
        self.lock = threading.Lock()
        self._doc = None

    def _read(self) -> dict:
        if self._doc is None:
            try:
                with open(self.path, encoding="utf-8") as fh:
                    self._doc = json.load(fh)
            except (OSError, ValueError):
                self._doc = {}
            if not isinstance(self._doc, dict):
                self._doc = {}
        return self._doc

    @staticmethod
    def _until(rec) -> float:
        """A record's end of mute; 0 for one that isn't a number (edited by hand, half written)."""
        try:
            return float((rec or {}).get("muted_until") or 0.0)
        except (TypeError, ValueError, AttributeError):
            return 0.0

    def _write(self) -> None:
        try:
            os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump(self._doc, fh, indent=1)
            os.replace(tmp, self.path)
        except OSError:
            pass

    def _live(self, rec: dict, now: float) -> list:
        return [t for t in rec.get("strikes", []) if now - float(t) < STRIKE_DAYS * 86400]

    def record(self, key: str, now: float | None = None, note: dict | None = None):
        """A new strike: (strikes in the last STRIKE_DAYS, "warn" | "mute", mute seconds, flag the moderators)."""
        now = time.time() if now is None else float(now)
        with self.lock:
            doc = self._read()
            rec = doc.setdefault(key, {})
            live = self._live(rec, now) + [now]
            rec["strikes"] = live
            n = len(live)
            mute = 0 if n <= 1 else (MUTE_SECOND if n == 2 else MUTE_THIRD)
            if mute:
                rec["muted_until"] = max(self._until(rec), now + mute)
            if note:
                rec.setdefault("notes", []).append(dict(note, at=round(now)))
                rec["notes"] = rec["notes"][-10:]
            self._write()
        return n, ("mute" if mute else "warn"), mute, n >= 3

    def muted(self, key: str, now: float | None = None) -> float:
        """Seconds of mute left (0: not muted)."""
        now = time.time() if now is None else float(now)
        with self.lock:
            return max(0.0, self._until(self._read().get(key)) - now)

    def keys(self) -> list:
        with self.lock:
            return list(self._read())

    def mute(self, key: str, seconds: float, now: float | None = None) -> None:
        now = time.time() if now is None else float(now)
        with self.lock:
            self._read().setdefault(key, {})["muted_until"] = now + max(0.0, float(seconds))
            self._write()

    def unmute(self, key: str) -> bool:
        with self.lock:
            rec = self._read().get(key)
            if not rec or not rec.get("muted_until"):
                return False
            rec["muted_until"] = 0.0
            self._write()
            return True

    def count(self, key: str, now: float | None = None) -> int:
        now = time.time() if now is None else float(now)
        with self.lock:
            return len(self._live(self._read().get(key) or {}, now))

    def take_back(self, key: str, now: float | None = None):
        """Staff's !unwarn (Dec 10): the latest live strike goes and any mute ends. None when there is none; else
        the strikes left in the last STRIKE_DAYS."""
        now = time.time() if now is None else float(now)
        with self.lock:
            rec = self._read().get(key)
            live = self._live(rec or {}, now)
            if not live:
                return None
            live.pop()
            rec["strikes"] = live
            rec["muted_until"] = 0.0
            self._write()
            return len(live)

    def notes(self, key: str) -> list:
        with self.lock:
            return list((self._read().get(key) or {}).get("notes") or [])

    def clear(self, key: str) -> None:
        with self.lock:
            self._read().pop(key, None)
            self._write()


def mute_words(seconds: float) -> str:
    """'1 hour', '24 hours', '12 minutes' for a mute's length or what is left of it"""
    s = int(round(seconds))
    if s >= 3600 and s % 3600 < 60:
        h = s // 3600
        return f"{h} hour" + ("s" if h != 1 else "")
    if s >= 3600:
        return f"{s // 3600} h {(s % 3600) // 60} min"
    m = max(1, (s + 59) // 60)
    return f"{m} minute" + ("s" if m != 1 else "")
