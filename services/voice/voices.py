"""The voice catalog: female voices across Indian English, Hindi and Telugu, each in three
modulations, plus the classic default. Keep the ids in sync with VOICES in
clients/desktop-ui/src/core/protocol.ts (both sides assert the same list in tests).

Two engines cover the three languages:

- **Kokoro** (the neural voice) speaks American English and Hindi. The Indian English voices
  are the Hindi speakers (Kokoro's `hf_alpha` / `hf_beta`) reading English phonemes — the
  accent lives in the voice model, the wording stays English. Hindi text should be Devanagari,
  which is what the model answers in when spoken to in Hindi.
- **espeak-ng** speaks Telugu (Kokoro has no Telugu). The sound is synthetic — honest robotic
  Telugu with female variants `f2`/`f3`/`f4`, modulated by pitch and tempo. Telugu text should
  be Telugu script. The lips follow loudness because espeak gives no phoneme timings.

Modulations are voice pair + tempo for Kokoro, and variant + pitch + tempo for espeak.
"""
from dataclasses import dataclass


@dataclass(frozen=True)
class VoiceSpec:
    id: str
    label: str
    language: str                    # "en-in", "hi", "te", "en"
    engine: str                      # "kokoro" | "espeak"
    kokoro_voice: str = ""
    speed: float = 1.0
    espeak_lang: str = ""
    variant: str = ""
    pitch: int = 55
    wpm: int = 160


CATALOG = [
    VoiceSpec("en_male_michael", "Michael — classic", "en", "kokoro",
              kokoro_voice="am_michael", speed=1.0),
    VoiceSpec("en_in_warm", "Indian English — warm", "en-in", "kokoro",
              kokoro_voice="hf_alpha", speed=0.92),
    VoiceSpec("en_in_bright", "Indian English — bright", "en-in", "kokoro",
              kokoro_voice="hf_beta", speed=1.05),
    VoiceSpec("en_in_calm", "Indian English — calm", "en-in", "kokoro",
              kokoro_voice="hf_alpha", speed=0.85),
    VoiceSpec("hi_warm", "Hindi — warm", "hi", "kokoro",
              kokoro_voice="hf_alpha", speed=0.95),
    VoiceSpec("hi_bright", "Hindi — bright", "hi", "kokoro",
              kokoro_voice="hf_beta", speed=1.06),
    VoiceSpec("hi_calm", "Hindi — calm", "hi", "kokoro",
              kokoro_voice="hf_alpha", speed=0.88),
    VoiceSpec("te_warm", "Telugu — warm", "te", "espeak",
              espeak_lang="te", variant="f2", pitch=52, wpm=152),
    VoiceSpec("te_bright", "Telugu — bright", "te", "espeak",
              espeak_lang="te", variant="f3", pitch=62, wpm=172),
    VoiceSpec("te_calm", "Telugu — calm", "te", "espeak",
              espeak_lang="te", variant="f4", pitch=46, wpm=138),
]

VOICES = {v.id: v for v in CATALOG}

KOKORO_LANG = {"en": "en-us", "en-in": "en-us", "hi": "hi"}   # what the phonemizer speaks

_espeak_cache: dict = {}


def by_id(voice_id):
    """The spec for a voice id — None means "the configured default voice"."""
    if not isinstance(voice_id, str):
        return None
    return VOICES.get(voice_id.strip().lower())


def speak(spec: VoiceSpec, text: str, tts):
    """-> (pcm s16le bytes, sample_rate, timings or None, has_timings)."""
    if spec.engine == "kokoro":
        pcm, sample_rate, timings = tts.speak(text, voice=spec.kokoro_voice,
                                              speed=spec.speed, lang=KOKORO_LANG[spec.language])
        return pcm, sample_rate, timings, bool(getattr(tts, "has_timings", False))
    synth = _espeak_cache.get(spec.id)
    if synth is None:
        from voice.espeak_tts import EspeakTTS
        synth = _espeak_cache[spec.id] = EspeakTTS(spec.espeak_lang, spec.variant,
                                                   spec.pitch, spec.wpm)
    pcm, sample_rate, timings = synth.speak(text)
    return pcm, sample_rate, timings, False


def describe():
    """The catalog as plain dicts, for docs and tests."""
    return [{"id": v.id, "label": v.label, "language": v.language, "engine": v.engine}
            for v in CATALOG]
