"""espeak must load where it lies: the sealed containers cannot execute files from tmpfs."""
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
