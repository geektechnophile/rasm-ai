"""Load espeak in place: phonemizer's copy-to-temp dance cannot work in the sealed stack.

phonemizer's EspeakAPI copies `libespeak-ng.so` into a temp directory and dlopens the copy,
so the wrapper can exist twice in one process. The voice container runs with a read-only root
filesystem and every writable mount is a noexec tmpfs (`/tmp`, `/dev/shm`, `/run`) — the copy
can never be mapped executable ("failed to map segment from shared object"), on any of them.
The shipped library itself loads fine from the image filesystem, and the voice service needs
exactly one wrapper per process, so we load it where it lies and skip the copy.

This is the phonemizer==3.6.0 `EspeakAPI.__init__` minus the copy (the package is pinned in
requirements.txt). The library stays loaded for the life of the process — kokoro's tokenizer
dlopens the same file, so nothing here may terminate or dlclose it. Call `install()` once
before any phonemization; it prints a marker line so `docker compose logs voice` can prove
the patched loader is the one running.
"""
import ctypes
import shutil
import tempfile
import weakref

MARKER = "espeak: loading libespeak-ng.so in place (phonemizer temp copy disabled)"


def install():
    from phonemizer.backend.espeak import api as espeak_api
    if getattr(espeak_api.EspeakAPI, "_jarvis_in_place", False):
        return

    def init(self, library, data_path=None):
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
            if self._library.espeak_Initialize(0x02, 0, data_path, 0) <= 0:
                raise RuntimeError('failed to initialize espeak shared library')
        except BaseException:
            shutil.rmtree(self._tempdir, ignore_errors=True)
            raise
        # phonemizer's own finalizer terminates and dlcloses the library it copied; ours is
        # shared in place (kokoro's tokenizer dlopens the same file), so only the helper dir
        # may ever be cleaned up here.
        weakref.finalize(self, shutil.rmtree, self._tempdir, True)
        self._library_path = library_path
        print(f"espeak: loaded in place from {library_path}", flush=True)

    espeak_api.EspeakAPI.__init__ = init
    espeak_api.EspeakAPI._jarvis_in_place = True
    print(MARKER, flush=True)
