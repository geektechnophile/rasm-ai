"""Energy from one utterance (design document, section 11.2 and Appendix D, part 8).

The score compares this message with the user's own normal of the last 14 days, not with an
average person. Fixed values stand in until there are 20 samples. Numbers come from the sound
itself: pace from words over speaking time, pauses from silence, pitch spread from the voice.
"""
import re
from datetime import datetime, time

WORDS = re.compile(r"\b[\w']+\b")

DEFAULTS = {"wpm": 145, "pause_share": 0.20, "pitch_sd": 2.5}


def energy(wpm, pause_share, pitch_sd, is_late, base, cfg):
    """base = the user's own normal. pause_share is 0-1, pitch_sd is in semitones (Appendix D)."""
    clamp = lambda x: max(0.0, min(1.0, x))
    slow = clamp((1 - wpm / base["wpm"]) / 0.35)
    pauses = clamp((pause_share - base["pause_share"]) / 0.25)
    flat = clamp((1 - pitch_sd / base["pitch_sd"]) / 0.50)
    score = round(0.35 * slow + 0.25 * pauses + 0.20 * flat + 0.20 * bool(is_late), 2)
    if score >= cfg["fatigue_on"]:
        mood = "fatigued"
    elif wpm >= base["wpm"] * cfg["scattered_ratio"]:
        mood = "scattered"
    elif abs(wpm / base["wpm"] - 1) <= 0.15 and pause_share <= base["pause_share"]:
        mood = "focused"
    else:
        mood = "neutral"
    return {"pace_wpm": round(min(max(wpm, 0), 400)), "fatigue_score": score, "mood_hint": mood}


def analyse(pcm, sample_rate, text):
    """One utterance in 16 kHz mono s16le: pace, silence share and pitch spread."""
    if not pcm:
        return 0.0, 0.0, 0.0
    import numpy as np
    sound = np.frombuffer(pcm, dtype="<i2").astype(np.float32) / 32768.0
    frame = max(1, int(sample_rate * 0.02))                      # 20 ms frames
    frames = sound[: len(sound) - len(sound) % frame].reshape(-1, frame)
    loud = np.sqrt((frames ** 2).mean(axis=1))
    threshold = max(0.01, float(loud.max()) * 0.08)              # silence = too quiet to be speech
    voiced = loud > threshold
    if not voiced.any():
        return 0.0, 1.0, 0.0
    speaking = int(voiced.sum()) * frame / sample_rate
    wpm = len(WORDS.findall(text)) / max(speaking, 0.1) * 60
    pause_share = 1.0 - float(voiced.mean())
    pitch_sd = float(_pitch_spread(sound, frames, voiced, sample_rate))
    return wpm, min(pause_share, 1.0), pitch_sd


def _pitch_spread(sound, frames, voiced, sample_rate):
    """Standard deviation of the voice's pitch, in semitones, over the voiced frames."""
    import numpy as np
    lows, high, step = int(sample_rate / 400), int(sample_rate / 60), 0.05
    notes = []
    for frame, keep in zip(frames, voiced):
        if not keep:
            continue
        window = frame - frame.mean()
        best, best_at = 0.0, 0
        for lag in range(lows, min(high, len(window) - 1), 2):
            score = float((window[:-lag] * window[lag:]).sum())
            if score > best:
                best, best_at = score, lag
        if best_at and best > 0:
            notes.append(12 * np.log2(sample_rate / best_at / 110.0))
    if len(notes) < 2:
        return 2.5
    notes = np.array(notes)
    return float(notes.std()) or step


def is_late(at_iso, late_night):
    """True when the clock is inside the late-night window (\"22:30\" to \"05:00\" by default)."""
    clock = datetime.fromisoformat(at_iso.replace("Z", "+00:00")).time()
    start = time.fromisoformat(late_night[0])
    end = time.fromisoformat(late_night[1])
    return clock >= start or clock < end
