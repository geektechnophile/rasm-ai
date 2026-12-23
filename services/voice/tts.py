"""Text to speech with local Kokoro (design document, sections 11.1 and 11.4).

First task of the sprint (section 11.4): check whether the chosen Kokoro file gives sound
timings. `has_timings` records the answer; the lips follow the timings when they exist and
fall back to loudness when they do not. The model files are fetched once by fetch_llms.sh.
"""
import os

from common.errors import Fault

from voice import espeak_nocopy
from voice.lip import shapes_from_loudness, shapes_from_timings

espeak_nocopy.install()   # before the first phonemization: no temp copy of libespeak-ng.so


class KokoroTTS:
    def __init__(self, folder, voice="am_michael", speed=1.0):
        self.folder, self.voice, self.speed = folder, voice, speed
        self._kokoro, self.has_timings = None, False

    def _load(self):
        if self._kokoro is not None:
            return self._kokoro
        model = os.path.join(self.folder, "kokoro-v1.0.onnx")
        voices = os.path.join(self.folder, "voices-v1.0.bin")
        if not (os.path.isfile(model) and os.path.isfile(voices)):
            raise Fault("E_MODEL", f"The voice model is not here yet. Run scripts/fetch_llms.sh (wanted {model}).")
        try:
            from kokoro_onnx import Kokoro
        except ImportError as e:
            raise Fault("E_MODEL", "kokoro-onnx is not installed in this image.") from e
        self._kokoro = Kokoro(model, voices)
        self.has_timings = self._probe()          # section 11.4: does this file give sound timings?
        return self._kokoro

    def _probe(self):
        """Ask the model for one word with timings. If it cannot, the lips follow loudness."""
        try:
            made = self._kokoro.create("test", voice=self.voice, speed=self.speed, lang="en-us",
                                       return_phonemes=True)
            timings = made[2] if isinstance(made, tuple) and len(made) > 2 else None
            return bool(timings)
        except Exception:
            return False

    def speak(self, text, voice=None, speed=None, lang="en-us"):
        """-> (audio as s16le bytes, sample_rate, phoneme timings or None).

        `voice`, `speed` and `lang` override the configured defaults per call — the voice
        catalog (voice/voices.py) drives them so one loaded model serves every voice.
        """
        import numpy as np
        kokoro = self._load()
        made = kokoro.create(text, voice=voice or self.voice,
                             speed=self.speed if speed is None else speed, lang=lang)
        if isinstance(made, tuple):
            sound, sample_rate = made[0], int(made[1])
            timings = made[2] if len(made) > 2 and self.has_timings else None
        else:
            sound, sample_rate, timings = made, 24000, None
        pcm = (np.clip(sound, -1, 1) * 32767).astype("<i2").tobytes()
        return pcm, sample_rate, timings


def chunk(text, lips_or_loudness, pcm, sample_rate, has_timings):
    """Fills one TtsChunk the way the contracts describe it."""
    import base64
    if has_timings:
        lips, loudness = shapes_from_timings(lips_or_loudness), []
    else:
        lips, loudness = shapes_from_loudness(pcm, sample_rate)
    return {
        "audio": base64.b64encode(pcm).decode(),
        "sample_rate": sample_rate,
        "audio_ms": round(len(pcm) / 2 / sample_rate * 1000),
        "lips": lips,
        "loudness": loudness,
        "has_timings": has_timings,
    }
