# SPDX-License-Identifier: AGPL-3.0-only
"""Self-hosted stand-in server for the Ironsight player launcher.

Implements the outer layers the player package fully specifies (pinned-TLS
account service, launch-credential TCP prefaces, encrypted UDP envelopes) and
leaves the retail game protocol behind them to pluggable frame handlers.
"""
