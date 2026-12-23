"""Demo stand-ins for the two voice models, used only when VOICE_FAKE=1 (the sandbox demo).

On the laptop the real faster-whisper and Kokoro models are fetched by scripts/fetch_llms.sh
and this file is never imported. It exists so the desktop app can show the whole voice path —
push to talk, transcript, speech and lips — before the weights are there.
"""
import numpy as np

from voice.lip import shapes_from_timings


class DemoSTT:
    def transcribe(self, pcm, sample_rate):
        seconds = max(0.3, len(pcm) / 2 / sample_rate)
        return f"I am talking to JARVIS for {seconds:.0f} seconds.", [("talking", 0.2, 0.6)]


class DemoTTS:
    has_timings = True                     # the demo answers the Sprint 3 question: yes, with timings

    def speak(self, text, **_voice_overrides):
        seconds = max(0.4, min(2.5, len(text) / 35))
        t = np.arange(int(24000 * seconds)) / 24000
        sound = (0.25 * np.sin(2 * np.pi * 180 * t) * (0.6 + 0.4 * np.sin(2 * np.pi * 2.2 * t))).astype("<i2").tobytes()
        letters = [c for c in text.lower() if c.isalpha()][:12] or ["a"]
        step = seconds / len(letters)
        timings = [(letter, i * step, (i + 1) * step) for i, letter in enumerate(letters)]
        return sound, 24000, timings
