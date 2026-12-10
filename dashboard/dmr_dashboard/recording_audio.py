# SPDX-License-Identifier: GPL-2.0-or-later
"""Optional offline AMBE+2 decoder. Does not capture traffic or enable recording."""
import ctypes
from pathlib import Path
import sys
import threading

_LOCK = threading.Lock()

def split_burst(burst):
    """264-bit DMR burst: 108 voice bits, 48 signaling bits, 108 voice bits."""
    if not isinstance(burst, bytes) or len(burst) != 33:
        raise ValueError('A DMR burst must contain 33 bytes')
    bits = ''.join(format(byte, '08b') for byte in burst)
    voice = bits[:108] + bits[156:]
    return tuple(int(voice[start:start+72], 2).to_bytes(9, 'big')
                 for start in (0, 72, 144))

class Decoder:
    def __init__(self, library=None):
        path = Path(library) if library is not None else Path(__file__).parent/'vocoder/libdmr-audio.so'
        self._library = ctypes.CDLL(str(path.resolve()))
        self._library.dmr_audio_abi.restype = ctypes.c_uint
        if self._library.dmr_audio_abi() != 1:
            raise ValueError('Unsupported recording decoder ABI')
        self._library.dmr_audio_new.restype = ctypes.c_void_p
        self._library.dmr_audio_new.argtypes = []
        self._library.dmr_audio_free.argtypes = [ctypes.c_void_p]
        self._library.dmr_audio_decode.argtypes = [
            ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint8), ctypes.c_uint,
            ctypes.POINTER(ctypes.c_int16), ctypes.c_uint, ctypes.POINTER(ctypes.c_uint)]
        self._library.dmr_audio_decode.restype = ctypes.c_int
        self._state = self._library.dmr_audio_new()
        if not self._state:
            raise MemoryError('Cannot allocate recording decoder')

    def frame(self, air):
        if not isinstance(air, bytes) or len(air) != 9:
            raise ValueError('An AMBE air frame must contain 9 bytes')
        with _LOCK:
            if not self._state:
                raise ValueError('Recording decoder is closed')
            encoded = (ctypes.c_uint8*9).from_buffer_copy(air)
            pcm = (ctypes.c_int16*160)()
            corrected = ctypes.c_uint()
            result = self._library.dmr_audio_decode(
                self._state, encoded, 9, pcm, 160, ctypes.byref(corrected))
            if result not in (0, 1):
                raise ValueError('Recording decoder rejected frame')
            audio = bytes(pcm) if sys.byteorder == 'little' else b''.join(
                int(sample).to_bytes(2, 'little', signed=True) for sample in pcm)
            return audio, {'corrected_bits': corrected.value, 'erased': result == 1}

    def close(self):
        with _LOCK:
            if self._state:
                self._library.dmr_audio_free(self._state)
                self._state = None

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()
