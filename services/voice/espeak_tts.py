"""espeak-ng speech for the languages Kokoro cannot say (Telugu today).

Kokoro speaks no Telugu, but the espeak-ng that ships with the voice service does. The sound
is synthetic — honest robotic Telugu with female variants — and the lips follow loudness
because espeak gives no phoneme timings. Everything runs on the one shared espeak instance
(see espeak_nocopy) under the same lock kokoro uses for phonemization.
"""
import ctypes

from common.errors import Fault

from voice import espeak_nocopy

_SINK: list = []
_CB = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.POINTER(ctypes.c_short), ctypes.c_int, ctypes.c_void_p)


def _collect(wav, numsamples, _events):
    if numsamples > 0:
        _SINK.extend(ctypes.cast(wav, ctypes.POINTER(ctypes.c_short * numsamples)).contents)
    return 0


_CALLBACK = _CB(_collect)          # registered once; must outlive every synthesis
_registered = False


class EspeakTTS:
    def __init__(self, language="te", variant=None, pitch=55, wpm=160):
        self.name = f"{language}+{variant}" if variant else language
        self.pitch, self.wpm = int(pitch), int(wpm)

    def speak(self, text):
        """-> (audio as s16le bytes, sample_rate, timings) — timings are None (loudness lips)."""
        global _registered
        st = espeak_nocopy.acquire()
        lib = st["library"]
        with espeak_nocopy.espeak_lock():
            if not _registered:
                lib.espeak_SetSynthCallback.argtypes = [_CB]
                lib.espeak_SetSynthCallback(_CALLBACK)
                lib.espeak_Synth.restype = ctypes.c_int
                lib.espeak_Synth.argtypes = [ctypes.c_char_p, ctypes.c_size_t, ctypes.c_uint,
                                             ctypes.c_int, ctypes.c_uint, ctypes.c_uint,
                                             ctypes.POINTER(ctypes.c_uint), ctypes.c_void_p]
                lib.espeak_SetVoiceByName.argtypes = [ctypes.c_char_p]
                lib.espeak_SetParameter.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_int]
                _registered = True
            _SINK.clear()
            if lib.espeak_SetVoiceByName(self.name.encode("utf8")) != 0:
                raise Fault("E_MODEL", f"espeak voice {self.name} is not in this build.")
            lib.espeak_SetParameter(1, self.wpm, 0)      # espeakRATE, words per minute
            lib.espeak_SetParameter(3, self.pitch, 0)    # espeakPITCH, 0..99
            raw = text.encode("utf8")
            if lib.espeak_Synth(raw, len(raw) + 1, 0, 0, 0, 1, None, None) != 0:   # 1 = espeakCHARS_UTF8
                raise Fault("E_MODEL", f"espeak could not say that in {self.name}.")
            import numpy as np
            pcm = np.fromiter((int(x) for x in _SINK), dtype="<i2").tobytes()
        return pcm, st["rate"], None
