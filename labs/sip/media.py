# SPDX-License-Identifier: GPL-2.0-or-later
"""Lab media path. One instance per talk spurt; mono S16LE at 8 kHz."""
import ctypes as c
import math
import struct
import sys

from dmr_dashboard.recording_audio import Decoder, split_burst

PCM_SIZE = 320
SILENCE = bytes.fromhex("b9e881526173002a6b")


class Encoder:
    def __init__(self, library):
        if sys.byteorder != "little":
            raise ValueError("Expected little-endian PCM")
        lib = self.lib = c.CDLL(str(library))
        lib.lab_create.argtypes = []
        lib.lab_create.restype = c.c_void_p
        lib.lab_encode.restype = c.c_bool
        lib.lab_encode.argtypes = [c.c_void_p, c.POINTER(c.c_int16), c.POINTER(c.c_uint8)]
        lib.lab_destroy.argtypes = [c.c_void_p]
        lib.lab_destroy.restype = None
        self.ptr = lib.lab_create()
        if not self.ptr:
            raise RuntimeError("No encoder")

    def frame(self, pcm):
        if len(pcm) != PCM_SIZE or not self.ptr:
            raise ValueError("Expected one 20 ms frame")
        out = (c.c_uint8*9)()
        samples = (c.c_int16*160).from_buffer_copy(pcm)
        if not self.lib.lab_encode(self.ptr, samples, out):
            raise ValueError("Failed AMBE encoding")
        return bytes(out)

    def close(self):
        if self.ptr:
            self.lib.lab_destroy(self.ptr)
            self.ptr = None


def test_tone(index, hz):
    # Deterministic synthetic source, not a recording.
    return struct.pack("<160h", *(int(8500 * math.sin(2*math.pi*hz*i/8000))
                                  for i in range(index*160, index*160+160)))


def retry_tone(index):
    """Descending pair after a group PTT failed to reach the phone."""
    if 10 <= index < 17:
        return bytes(PCM_SIZE)
    return test_tone(index, 980 if index < 10 else 470)


def ring(index):
    """Two short, distinct bursts with silence between. No caller speech."""
    i = index % 90
    if i < 14 or 20 <= i < 34:
        return test_tone(i, 630 if i < 14 else 880)
    return bytes(PCM_SIZE)
