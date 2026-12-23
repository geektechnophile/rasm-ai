"""The lips that go with the sound (design document, section 11.4).

With Kokoro sound timings the mouth makes one of 8 shapes per sound. Without them, the mouth
opens by loudness. Either way the desktop app gets shapes timed against the audio clock, and
the sound stays within 45 ms ahead or 125 ms behind the lips.
"""
from common.contracts import LipMove

# The 8 shapes of section 11.4, and the sounds that make them.
SHAPES = {
    "closed": "pbm",
    "teeth": "fv",
    "tongue": "l",
    "wide": "eestd",
    "open": "a",
    "round": "oouw",
}
VOWEL_SHAPE = {"a": "open", "e": "wide", "i": "wide", "o": "round", "u": "round"}


def shape_for(phoneme):
    sound = (phoneme or "").strip().lower()
    if sound.startswith("th"):
        return "tongue"
    letter = sound[:1]
    for shape, letters in SHAPES.items():
        if letter in letters:
            return shape
    return "relaxed"


def shapes_from_timings(timings):
    """Kokoro's (phoneme, start, end) list -> the mouth moves, in milliseconds."""
    moves = []
    for phoneme, start, end in timings:
        at, dur = round(start * 1000), max(1, round((end - start) * 1000))
        shape = "rest" if phoneme in ("", " ", "_", "<pad>") else shape_for(phoneme)
        if moves and moves[-1]["shape"] == shape:
            moves[-1]["dur_ms"] += dur
        else:
            moves.append({"shape": shape, "at_ms": at, "dur_ms": dur})
    return [LipMove(**m).model_dump() for m in moves]


def shapes_from_loudness(pcm, sample_rate, window_ms=50):
    """No timings: the mouth opens with the sound, as in v1.0. Returns (moves, loudness)."""
    import numpy as np
    sound = np.frombuffer(pcm, dtype="<i2").astype(np.float32) / 32768.0
    window = max(1, int(sample_rate * window_ms / 1000))
    steps = max(1, len(sound) // window)
    levels = []
    for i in range(steps):
        piece = sound[i * window:(i + 1) * window]
        levels.append(float(np.sqrt((piece ** 2).mean())))
    peak = max(levels, default=0.0) or 1.0
    levels = [round(min(1.0, level / peak), 3) for level in levels]
    moves, shape = [], None
    for i, level in enumerate(levels):
        now = "rest" if level < 0.05 else "open" if level > 0.5 else "relaxed"
        if now != shape:
            shape = now
            moves.append({"shape": shape, "at_ms": i * window_ms, "dur_ms": window_ms})
        else:
            moves[-1]["dur_ms"] += window_ms
    return [LipMove(**m).model_dump() for m in moves], levels
