# The shared avatar event contract (the Jinx avatar feature).
# One source of truth for the backend router and the React Native clients.
from typing import Literal

from pydantic import BaseModel, Field

AvatarState = Literal["IDLE", "WALKING", "LISTENING", "SPEAKING", "EXCITED", "ANGRY", "LAUGHING", "SLEEPING"]
ExpressionId = Literal["sly_smirk", "bored", "angry_soot", "manic_pink", "scream_rage", "sad_downturned"]
PersonaId = Literal["architect", "skeptic", "lateral", "deadpool"]


class AvatarEvent(BaseModel):
    state: AvatarState
    expression: ExpressionId
    persona: PersonaId = "architect"
    intensity: float = Field(ge=0.0, le=1.0)
    audio_level: float = Field(default=0.0, ge=0.0, le=1.0)
    caption: str = ""
    watch_summary: str = Field(default="", max_length=140)
