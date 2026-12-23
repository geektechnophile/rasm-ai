"""The state mapper: persona and mood decide the face (design document, section 11.3).

The reply starts with a "mood:" line that the model writes and this module's callers strip away.
If it is missing, the persona's own face is used. Transient states (listening, thinking, speaking)
layer on top and give the desktop UI its animation parameters.
"""
from common.contracts import ExpressionState

MOODS = ("neutral", "smile", "smirk", "surprised", "thoughtful", "eye_roll")

# persona: (eyes, ears, lips, blinks per minute, lip movement range, ears tilted by, gaze wanders)
PERSONA = {
    "jarvis":    ("neutral", "idle", "rest", 12, 1.0, 0, False),
    "architect": ("neutral", "idle", "rest", 12, 1.0, 0, False),
    "skeptic":   ("squint_asym", "tilt", "rest", 10, 1.0, 8, False),
    "lateral":   ("wide", "pulse", "rest", 18, 1.2, 0, True),
    "deadpool":  ("wink", "tilt", "smirk", 14, 1.3, 12, True),
}
MOOD_FACE = {                              # what one mood changes
    "neutral":   (None, None),
    "smile":     (None, "smile"),
    "smirk":     (None, "smirk"),
    "surprised": ("wide", None),
    "thoughtful": ("narrowed", "purse"),
    "eye_roll":  ("eye_roll", "smirk"),
}
STATE_FACE = {                             # transient states, what they change
    "listening":    (None, "pulse", None),      # ears ripple with the voice
    "thinking":     ("narrowed", None, None),   # eyes narrow and look up
    "speaking":     (None, None, "speak"),
    "breakthrough": ("wide", None, "smile"),    # a breakthrough idea
    "background":   (None, "pulse", None),      # slow ear pulse, drawn slower
    "locked":       ("closed", "idle", "rest"),
}


def face(persona="jarvis", mood=None, state="idle"):
    """ExpressionState plus the numbers the 60fps renderer animates with."""
    eyes, ears, lips, blinks, lip_range, tilt, wander = PERSONA.get(persona, PERSONA["jarvis"])
    if mood in MOOD_FACE:
        eyes, lips = _two(MOOD_FACE[mood], eyes, lips)
    style = {"blink_rate": blinks, "lip_range": lip_range, "ear_tilt_deg": tilt, "gaze_wander": wander,
             "state": state, "mood": mood or "neutral", "persona": persona}
    if state in STATE_FACE:
        eyes, ears, lips = _three(STATE_FACE[state], eyes, ears, lips)
        if state == "background":
            style["blink_rate"] = max(6, blinks - 4)
    return ExpressionState(eyes=eyes, ears=ears, nose="nod" if mood == "smile" and state == "idle" else "neutral",
                           lips=lips), style


def _two(change, eyes, lips):
    return (change[0] or eyes), (change[1] or lips)


def _three(change, eyes, ears, lips):
    return (change[0] or eyes), (change[1] or ears), (change[2] or lips)


class MoodStripper:
    """Takes the reply apart: the leading "mood:" line, then the text you see.

    Only a buffer that could still become a mood line is held back; anything else streams
    through at once, piece by piece, so a reply without a mood line is never delayed.
    """
    def __init__(self):
        self.pending, self.mood, self.done = [], None, False

    def feed(self, piece):
        """Yields ("mood", name) at most once, then ("text", piece) lines."""
        if self.done:
            return [("text", piece)]
        self.pending.append(piece)
        joined = "".join(self.pending)
        if "\n" in joined:
            head, rest = joined.split("\n", 1)
            stripped = head.strip().lower()
            if stripped.startswith("mood:") and stripped[5:].strip() in MOODS:
                self.mood, self.done = stripped[5:].strip(), True
                self.pending = []
                return [("mood", self.mood)] + ([("text", rest)] if rest else [])
            return self._no_mood()
        if not any(f"mood: {name}".startswith(joined.strip().lower()) for name in MOODS):
            return self._no_mood()                       # it can never be a mood line
        return []

    def close(self):
        """End of the answer: anything held back is ordinary text."""
        return self._no_mood() if not self.done else []

    def _no_mood(self):
        self.done, out, self.pending = True, [], self.pending
        out += [("text", p) for p in self.pending]
        self.pending = []
        return out
