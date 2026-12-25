# SPDX-License-Identifier: AGPL-3.0-only
"""All relays of one start of the game, together: all of them run, or none."""
from __future__ import annotations

import logging
import threading
import time

from .tcp_forwarder import ForwarderConfig, TCPForwarder, check_listen_host, where
from .udp_forwarder import UDPForwarder, UDPForwarderConfig

log = logging.getLogger(__name__)

START_SECONDS = 10.0                         # for each relay, to open its port
STOP_SECONDS = 4.0                           # for all of them together


class RelaysNotStarted(RuntimeError):
    """The text says which one."""


class RegionalRelayService:
    """tcp and udp: the relays' settings. additional: other services that belong to this start, each with
    serve_forever(), wait_until_ready(seconds) and shutdown(); they start before the UDP relays, which may lead to them.
    tcp_handlers: {lane: handler}, udp_extras: {listen port: extras}; see TCPForwarder and UDPForwarder."""

    def __init__(self, tcp: list[ForwarderConfig], udp: list[UDPForwarderConfig], *, additional=(), tcp_handlers=None,
                 udp_extras=None) -> None:
        self._check(tcp, udp)
        handlers, extras = tcp_handlers or {}, udp_extras or {}
        self.tcp = [TCPForwarder(config, handlers.get(config.relay_lane)) for config in tcp]
        self.udp = [UDPForwarder(config, extras.get(config.listen_port)) for config in udp]
        self._parts = [*self.tcp, *additional, *self.udp]
        self._threads: list[threading.Thread] = []
        self._closing = False

    @staticmethod
    def _check(tcp, udp) -> None:
        launches = {config.launch_credential.launch_id if config.launch_credential else None for config in (*tcp, *udp)}
        if len(launches) > 1:
            raise ValueError("all relays belong to one sign-in")
        for kind, configs in (("TCP", tcp), ("UDP", udp)):
            ports = [config.listen_port for config in configs if config.listen_port]
            if len(set(ports)) != len(ports):
                raise ValueError(f"a {kind} port is named twice")
            for config in configs:
                check_listen_host(config.listen_host)

    def start(self) -> None:
        """Open all ports. If one can't be opened, the others are closed again and it is an error."""
        try:
            for part in self._parts:
                thread = threading.Thread(target=self._run, args=(part,), daemon=True, name=type(part).__name__)
                self._threads.append(thread)
                thread.start()
                if not part.wait_until_ready(START_SECONDS):
                    raise RelaysNotStarted(f"a relay didn't start: {_name(part)}")
        except BaseException:
            self.close()
            raise

    def _run(self, part) -> None:
        try:
            part.serve_forever()
        except Exception as exc:
            log.error("%s: ended: %s%s", _name(part), where(exc), f", error {exc.errno}" if isinstance(exc, OSError) else "")
            return
        if not self._closing:
            log.error("%s: ended by itself", _name(part))

    def failed(self) -> bool:
        """Has a relay ended that shouldn't have?"""
        return not self._closing and any(not thread.is_alive() for thread in self._threads)

    def close(self) -> None:
        self._closing = True
        for part in reversed(self._parts[:len(self._threads)]):
            try:
                part.shutdown()
            except Exception as exc:
                log.error("%s: didn't stop: %s", _name(part), where(exc))
        until = time.monotonic() + STOP_SECONDS
        for thread in self._threads:
            if thread.is_alive():
                thread.join(max(0.0, until - time.monotonic()))


def _name(part) -> str:
    config = getattr(part, "config", None)
    port = getattr(config, "listen_port", None)
    return type(part).__name__ + (f" {port}" if port else "")
