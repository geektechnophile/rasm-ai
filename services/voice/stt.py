"""Speech to text with local faster-whisper (design document, section 11.1).

The model is fetched once by scripts/fetch_llms.sh and loaded from disk — never from the
internet. faster-whisper carries huggingface_hub for downloads; this service only ever passes
it a local folder, and the netguard would block any download anyway.
"""
from common.errors import Fault


class WhisperSTT:
    def __init__(self, folder, model="small.en", compute_type="int8", threads=6):
        self.folder, self.model, self.compute_type, self.threads = folder, model, compute_type, threads
        self._whisper = None

    def _load(self):
        if self._whisper is not None:
            return self._whisper
        import os
        path = os.path.join(self.folder, self.model)
        if not os.path.isdir(path):
            raise Fault("E_MODEL", f"The speech model is not here yet. Run scripts/fetch_llms.sh (wanted {path}).")
        try:
            from faster_whisper import WhisperModel
        except ImportError as e:
            raise Fault("E_MODEL", "faster-whisper is not installed in this image.") from e
        self._whisper = WhisperModel(path, device="cpu", compute_type=self.compute_type, cpu_threads=self.threads)
        return self._whisper

    def transcribe(self, pcm, sample_rate):
        """16 kHz mono s16le -> (text, words as (word, start, end) in seconds)."""
        import numpy as np
        sound = np.frombuffer(pcm, dtype="<i2").astype(np.float32) / 32768.0
        segments, _ = self._load().transcribe(sound, language="en", word_timestamps=True, beam_size=1)
        words, text = [], []
        for segment in segments:
            text.append(segment.text.strip())
            for word in segment.words or []:
                words.append((word.word.strip(), word.start, word.end))
        return " ".join(t for t in text if t), words
