# SPDX-License-Identifier: AGPL-3.0-only
"""Stop login_flow's background round thread ("snd-rounds") while a test
module drives Search and Destroy by hand.

The thread pumps any active SND round every 0.2 s, and with nobody in
matchstate.MATCH it resets the rounds (snd.reset, Nov 1). A test that set up
snd.S itself could lose it halfway: KeyError 'carrier', or a dropped bomb
message missing (Nov 2, two full-suite runs in a row). Use it as

    from quiet_pumps import setUpModule, tearDownModule  # noqa: F401
"""
import threading

from sightline_dev import login_flow


def setUpModule():
    login_flow._SND_THREAD_TOKEN = object()      # the running loop ends at its next pass
    for th in threading.enumerate():
        if th.name == "snd-rounds" and th is not threading.current_thread():
            th.join(2.0)


def tearDownModule():
    token = login_flow._SND_THREAD_TOKEN = object()
    threading.Thread(target=login_flow._snd_thread, args=(token,), daemon=True,
                     name="snd-rounds").start()
