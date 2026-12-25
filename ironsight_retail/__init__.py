# SPDX-License-Identifier: AGPL-3.0-only
"""What the server and the launcher of an Ironsight server have in common.

protocol        the game's own messages on TCP
relay_identity  how the launcher proves whose connection it is, and the encryption of the match packets
auth_wire       what a sign-in answer is made of
auth_client     signing in, from the player's side

Launcher and server can be of different ages, so the bytes described in these files can't be changed on one side only.
"""
from .protocol import Frame, FrameDecoder, encode_frame

__all__ = ["Frame", "FrameDecoder", "encode_frame"]
