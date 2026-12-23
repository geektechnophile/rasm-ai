"""One shared espeak instance: phonemizer's copy-to-temp dance cannot work in the sealed stack.

phonemizer's EspeakAPI copies `libespeak-ng.so` into a temp directory and dlopens the copy so
each wrapper owns espeak's process-global state. The voice container runs with a read-only root
filesystem where every writable mount is a noexec tmpfs — the copy can never be mapped
executable. The shipped library loads fine in place from the image filesystem, and this module
makes that single in-place instance safe to share:

- `install()` replaces `EspeakAPI.__init__` with the phonemizer==3.6.0 code minus the copy
  (the package is pinned in requirements.txt). The first construction initializes espeak once;
  every later wrapper reuses the same library, so nothing is ever terminated or dlclosed
  (kokoro's tokenizer dlopens the same file).
- Because all wrappers now share one espeak, each wrapper re-asserts its own voice before it
  phonemizes — otherwise the last voice set (say, the Telugu synthesizer) would leak into the
  next phonemization.
- Mixed-script text makes espeak insert `(en)`/`(hi)` language flags that Kokoro would read as
  phonemes; `phonemizer.phonemize` gets `language_switch="remove-flags"` by default.

`acquire()` returns the shared state for the espeak synthesizer; `espeak_lock()` is the lock
kokoro holds around phonemization. Both sides must hold it while touching espeak.
"""
import ctypes
import shutil
import tempfile
import threading

MARKER = "espeak: loading libespeak-ng.so in place (phonemizer temp copy disabled)"

_state: dict = {}           # library, path, tempdir, rate — one per process
_lock = None                # shared with kokoro_onnx.tokenizer when that is importable


def install():
    from phonemizer.backend.espeak import api as espeak_api
    if getattr(espeak_api.EspeakAPI, "_jarvis_in_place", False):
        return

    def init(self, library, data_path=None):
        if _state:
            self._library = _state["library"]
            self._library_path = _state["path"]
            self._tempdir = _state["tempdir"]
            return
        self._library = None
        loaded = ctypes.cdll.LoadLibrary(str(library))
        library_path = self._shared_library_path(loaded)
        self._tempdir = tempfile.mkdtemp()      # only backs the long-data-path link below
        try:
            self._library = loaded              # keep the first load instead of a copy
            version = self._version()
            if version < (1, 48):
                raise RuntimeError(f'espeak-{".".join(map(str, version))} is not supported, '
                                   'phonemizer requires espeak>=1.48')
            if data_path is not None:
                data_path = self._data_path_argument(data_path, version, self._tempdir)
            rate = int(self._library.espeak_Initialize(0x02, 0, data_path, 0))
            if rate <= 0:
                raise RuntimeError('failed to initialize espeak shared library')
        except BaseException:
            shutil.rmtree(self._tempdir, ignore_errors=True)
            raise
        self._library_path = library_path
        _state.update(library=self._library, path=library_path, tempdir=self._tempdir, rate=rate)
        print(f"espeak: loaded in place from {library_path}", flush=True)

    espeak_api.EspeakAPI.__init__ = init
    espeak_api.EspeakAPI._jarvis_in_place = True

    # espeak's voice is process-global: with one shared library, every wrapper and the Telugu
    # synthesizer must re-assert their own voice before use.
    from phonemizer.backend.espeak import wrapper as wrap_mod
    if not getattr(wrap_mod.EspeakWrapper, "_jarvis_voice_guard", False):
        orig_text_to_phonemes = wrap_mod.EspeakWrapper.text_to_phonemes

        def text_to_phonemes(self, text, tie=False):
            voice = getattr(self, "_voice", None)
            if voice is not None:
                self._espeak.set_voice_by_name(voice.identifier.encode("utf8"))
            return orig_text_to_phonemes(self, text, tie)

        wrap_mod.EspeakWrapper.text_to_phonemes = text_to_phonemes
        wrap_mod.EspeakWrapper._jarvis_voice_guard = True

    # (en)/(hi) switch flags must never reach Kokoro: its vocab filter would keep the letters.
    import phonemizer
    if not getattr(phonemizer.phonemize, "_jarvis_no_flags", False):
        orig_phonemize = phonemizer.phonemize

        def phonemize(*args, **kwargs):
            kwargs.setdefault("language_switch", "remove-flags")
            return orig_phonemize(*args, **kwargs)

        phonemizer.phonemize = phonemize
        phonemizer.phonemize._jarvis_no_flags = True

    print(MARKER, flush=True)


def acquire() -> dict:
    """The shared, initialized espeak library — loaded in place on first use."""
    install()
    if not _state:
        import espeakng_loader
        from phonemizer.backend.espeak import api as espeak_api
        espeak_api.EspeakAPI(espeakng_loader.get_library_path(), espeakng_loader.get_data_path())
    return _state


def espeak_lock():
    """The lock kokoro holds around phonemization; synthesis must take the same one."""
    global _lock
    if _lock is None:
        try:
            from kokoro_onnx.tokenizer import _espeak_lock
            _lock = _espeak_lock
        except Exception:
            _lock = threading.Lock()
    return _lock
