# SPDX-License-Identifier: GPL-2.0-or-later
"""DMR frames shared by the standalone process and virtual handset."""
from contextlib import closing
from functools import lru_cache
import subprocess

from media import Encoder
from peers import LAB


@lru_cache(maxsize=12)
def templates(src, dst, kind="pc"):
    raw = subprocess.check_output([str(LAB / "templates"), str(src), str(dst), kind])
    assert len(raw) == 264
    return [raw[n:n+33] for n in range(0, 264, 33)]


def encode(pcm):
    with closing(Encoder(LAB / "air.so")) as enc:
        return b"".join(enc.frame(frame) for frame in pcm)


def burst(template, payload):
    assert len(payload) == 27
    bits = int.from_bytes(payload, "big")
    field = int.from_bytes(template, "big") & (((1 << 48) - 1) << 108)
    return (((bits >> 108) << 156) | field | (bits & ((1 << 108)-1))).to_bytes(33, "big")
