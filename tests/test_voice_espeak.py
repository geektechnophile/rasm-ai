"""espeak must load where it lies, and one shared instance must serve every language.

The sealed containers cannot execute files from tmpfs, so phonemizer's temp copy can never
load. All wrappers and the Telugu synthesizer share one in-place instance, so voices must
never leak from one into the next phonemization.
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "services")]

from voice import espeak_nocopy                                     # noqa: E402


def test_espeak_loads_in_place_and_phonemizes(monkeypatch):
    """If phonemizer copies the library to a temp dir, the test fails — that copy can never load."""
    import espeakng_loader
    import phonemizer
    import shutil
    from phonemizer.backend.espeak.wrapper import EspeakWrapper

    espeak_nocopy.install()
    EspeakWrapper.set_library(espeakng_loader.get_library_path())   # as kokoro_onnx does
    EspeakWrapper.set_data_path(espeakng_loader.get_data_path())

    def boom(*args, **kwargs):
        raise AssertionError("the library must not be copied to a temp dir")

    monkeypatch.setattr(shutil, "copy", boom)
    out = phonemizer.phonemize("hello world", backend="espeak", language="en-us")
    assert out.strip()


def test_install_is_idempotent():
    espeak_nocopy.install()
    espeak_nocopy.install()
    from phonemizer.backend.espeak.api import EspeakAPI
    assert EspeakAPI._jarvis_in_place is True


def _phonemize(text, lang):
    import phonemizer
    espeak_nocopy.install()
    return phonemizer.phonemize(text, backend="espeak", language=lang,
                                preserve_punctuation=True, with_stress=True).strip()


def test_languages_do_not_leak_into_each_other():
    """One shared espeak: each phonemization must re-assert its own voice (regression).

    Before the voice guard, the second English phonemization came back with (en)/(hi) switch
    flags — the Hindi voice was still selected — and Kokoro would have read the letters in
    those flags as phonemes.
    """
    first = _phonemize("hello", "en-us")
    _phonemize("नमस्ते", "hi")
    again = _phonemize("hello", "en-us")
    assert again == first and "(" not in again


def test_language_switch_flags_never_reach_the_output():
    out = _phonemize("hello नमस्ते", "hi")
    assert "(" not in out and ")" not in out and out.strip()


def test_the_telugu_synth_speaks_with_distinct_modulations():
    from voice.espeak_tts import EspeakTTS
    warm = EspeakTTS("te", "f2", 52, 152)
    pcm, rate, timings = warm.speak("నమస్తే, ఎలా ఉన్నారు?")
    assert rate == 22050 and timings is None and len(pcm) > 8000       # loudness lips, real audio
    bright = EspeakTTS("te", "f3", 62, 172)
    pcm2, _, _ = bright.speak("నమస్తే, ఎలా ఉన్నారు?")
    assert pcm2 != pcm and abs(len(pcm2) - len(pcm)) / len(pcm) < 0.25  # same words, different voice
