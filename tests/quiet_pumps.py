# SPDX-License-Identifier: AGPL-3.0-only
"""Stop login_flow's background round thread ("snd-rounds") while a test
module drives Search and Destroy by hand.

The thread pumps any active SND round every 0.2 s, and with nobody in
matchstate.MATCH it resets the rounds (snd.reset, Nov 1). A test that set up
snd.S itself could lose it halfway: KeyError 'carrier', or a dropped bomb
message missing (Nov 2, two full-suite runs in a row). It also takes out
the players who sent no match traffic (login_flow._reap_silent), and the
launch ids of the tests (b"B" * 16 ...) are the same everywhere: an entry
time an earlier test left was old by then, so a player went in the middle
of a later test's setUp (Dec 27: bots._PLAYERS[B] gone in ReviveHold).
Those traces go with the module now. Use it as

    from quiet_pumps import setUpModule, tearDownModule  # noqa: F401
"""
import threading

from sightline_dev import login_flow


def setUpModule():
    login_flow._SND_THREAD_TOKEN = object()      # the running loop ends at its next pass
    for th in threading.enumerate():
        if th.name == "snd-rounds" and th is not threading.current_thread():
            th.join(2.0)
    forget_players()


def forget_players():
    """What an earlier module left of its players' entries and traffic (before the loop looks again)."""
    for d in (login_flow._entered_at, login_flow._udp_seen, login_flow._udp_warned, login_flow._udp_never_out):
        d.clear()


def tearDownModule():
    forget_players()
    token = login_flow._SND_THREAD_TOKEN = object()
    threading.Thread(target=login_flow._snd_thread, args=(token,), daemon=True,
                     name="snd-rounds").start()
