from typing import Annotated, Literal
from pydantic import BaseModel, ConfigDict, Field

Domain = Literal["personal", "professional", "mixed"]
Persona = Literal["architect", "skeptic", "lateral", "deadpool"]
Device = Literal["laptop", "phone", "watch"]
Score = Annotated[float, Field(ge=0, le=1)]


class M(BaseModel):
    model_config = ConfigDict(extra="forbid")


# ----- records -----
class EnergyState(M):
    pace_wpm: int = Field(ge=0, le=400)
    fatigue_score: Score
    mood_hint: Literal["neutral", "focused", "scattered", "fatigued"]


class ThoughtSeed(M):
    id: str
    source_device: Device
    domain: Domain = "mixed"
    captured_at: str
    transcript: str | None = None                # null until speech-to-text has run
    audio_sha256: str | None = None              # new: link to the encrypted recording
    energy_state: EnergyState | None = None
    status: Literal["seed", "active", "stalled", "shipped", "archived"] = "seed"
    thread_id: str | None = None                 # new: which idea thread it belongs to
    linked_principles: list[str] = []
    last_touched_at: str                         # new: needed for the 30-day Half-Life rule
    sync_version: int = 1


class ExpressionState(M):
    eyes: Literal["neutral", "narrowed", "wide", "wink", "eye_roll", "squint_asym", "closed"]
    ears: Literal["idle", "listening", "pulse", "tilt"]
    nose: Literal["neutral", "nod"]
    lips: Literal["rest", "speak", "smile", "smirk", "purse"]


class PersonaResponse(M):
    persona: Persona | Literal["jarvis"]         # "jarvis" = the merged Boardroom voice
    device_tier: Device
    text: str
    expression_state: ExpressionState
    haptic_pattern: Literal["none", "single_pulse", "double_tap", "nudge"] = "none"
    source_ids: list[str] = []                   # new: memory items the answer relied on


# ----- what the LLM must return (sent to Ollama as the "format" schema) -----
class Critique(M):                               # one silent Boardroom member
    point: str = Field(max_length=240)
    why: str = Field(max_length=240)
    severity: int = Field(ge=1, le=5)


class ToolChoice(M):                             # PLAN, first call: pick the tool
    reason: str = Field(max_length=300)
    tool: str                                    # enum is filled in at runtime from the allowed tools
    expected: str = Field(max_length=200)


class Reflection(M):
    goal_met: bool
    problem: str | None = Field(default=None, max_length=300)
    lesson: str | None = Field(default=None, max_length=200)


class ProgressItem(M):
    kind: Literal["win", "blocker", "open_loop", "habit"]
    domain: Literal["personal", "professional"]
    text: str = Field(max_length=200)
    goal_hint: str | None = None
    quote: str                                   # must be copied exactly from the user's message
    confidence: Score


class ProgressItems(M):
    items: list[ProgressItem] = Field(max_length=6)


class SeedCard(M):                               # voice note -> structured concept note
    title: str = Field(max_length=60)
    domain: Domain
    tags: list[str] = Field(max_length=3)
    idea: str = Field(max_length=300)
    why_it_matters: str | None = Field(default=None, max_length=200)
    open_questions: list[str] = Field(max_length=3)
    next_step: str | None = Field(default=None, max_length=160)


class LinkVerdict(M):
    related: bool
    reason: str = Field(max_length=200)
    confidence: Score


class QuestionPack(M):
    questions: list[str] = Field(min_length=5, max_length=5)


class ContradictionVerdict(M):
    relation: Literal["contradicts", "tension", "consistent", "unrelated"]
    quote_new: str                               # exact words from the new idea
    quote_old: str                               # exact words from the stored principle
    explanation: str = Field(max_length=300)
    confidence: Score


# ----- voice (section 11) -----
LipShape = Literal["closed", "teeth", "tongue", "wide", "open", "round", "relaxed", "rest"]


class LipMove(M):
    """One mouth shape, timed against the audio clock (section 11.4)."""
    shape: LipShape
    at_ms: int = Field(ge=0)
    dur_ms: int = Field(gt=0)


class TtsChunk(M):
    """One spoken piece: the sound, and the lips that go with it."""
    audio: str                                             # base64 of 16 kHz mono s16le PCM
    sample_rate: int = 16_000
    audio_ms: int = Field(ge=0)
    lips: list[LipMove] = []
    loudness: list[float] = []                             # 0-1, for mouths without timings
    has_timings: bool = False


class Transcript(M):
    """One finished utterance, and the energy the user spoke it with (section 11.2)."""
    text: str
    energy: EnergyState
    duration_ms: int = Field(ge=0)


class HostReport(M):
    """What the desktop app reports every 10 seconds (design document, section 11.6)."""
    at: str
    idle_seconds: int = Field(ge=0)
    on_ac: bool
    gpu_temp_c: int | None = None
    gpu_used_mb: int | None = None


# ----- realtime channel (WebSocket) -----
class Event(M):
    v: Literal[1] = 1
    id: str
    ts: str
    type: str                                    # see the event table in section 15 of the design
    session_id: str | None = None
    payload: dict = {}


def quote_is_real(quote: str, source: str) -> bool:
    """Drops claims the model made up: the quote must exist in the source text."""
    norm = lambda s: " ".join(s.lower().split())
    return len(norm(quote)) >= 8 and norm(quote) in norm(source)


def flat_schema(model) -> dict:
    """JSON schema with every $ref written out, ready to send to Ollama as "format"."""
    schema = model.model_json_schema()
    defs = schema.pop("$defs", {})

    def walk(x):
        if isinstance(x, dict):
            return walk(defs[x["$ref"].split("/")[-1]]) if "$ref" in x else {k: walk(v) for k, v in x.items()}
        return [walk(v) for v in x] if isinstance(x, list) else x
    return walk(schema)
