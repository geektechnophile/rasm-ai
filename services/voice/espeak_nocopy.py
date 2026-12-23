"""Load espeak in place: phonemizer's copy-to-temp dance cannot work in the sealed stack.

phonemizer's EspeakAPI copies `libespeak-ng.so` into a temp directory and dlopens the copy,
so the wrapper can exist twice in one process. In the JARVIS containers every writable mount
is a tmpfs, and tmpfs files cannot be mapped executable ("failed to map segment from shared
object") — so the copy can never load, on /tmp or /dev/shm alike. The voice service needs
exactly one wrapper per process, so we load the shipped library where it already lies (the
image filesystem, where phonemizer's own first load succeeds) and skip the copy.

This is the phonemizer==3.6.0 `EspeakAPI.__init__` minus the copy; the package is pinned
with its hashes in requirements.txt. Call `install()` once before any phonemization.
"""
import ctypes
import shutil
import tempfile
import weakref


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
            if self._library is not None:
                self._unload(self._library)
            shutil.rmtree(self._tempdir, ignore_errors=True)
            raise
        weakref.finalize(self, self._delete, self._library, self._tempdir)
        self._library_path = library_path

    espeak_api.EspeakAPI.__init__ = init
    espeak_api.EspeakAPI._jarvis_in_place = True
