"""The local avatar router: LLM mood/persona/intensity to AvatarEvent over one WebSocket.

It listens on the laptop only (default 0.0.0.0:8765, path /avatar), never calls out, and
enforces the rules the clients must not be trusted with — like the Deadpool persona's
one-sentence cap in the watch summary. The React Native clients speak this protocol:

    ws://<laptop>:8765/avatar            events flow down as AvatarEvent JSON
    POST /internal/v1/avatar/event       the brain/agent pushes mood, persona, intensity
    GET  /internal/v1/avatar/state       the last event (for reconnecting clients)

Run: python services/avatar_router.py            (or in the JARVIS compose stack)
"""
import asyncio
import json
import os
import re

from pydantic import BaseModel, Field   # noqa: F401
from starlette.applications import Starlette
from starlette.responses import JSONResponse
from starlette.routing import Route, WebSocketRoute
from starlette.websockets import WebSocket, WebSocketDisconnect

try:
    from schemas.avatar_event import AvatarEvent, ExpressionId, PersonaId
except ImportError:                                     # inside the app image: same contract, inlined
    from typing import Literal
    from pydantic import BaseModel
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

HOST = os.environ.get("AVATAR_HOST", "0.0.0.0")
PORT = int(os.environ.get("AVATAR_PORT", "8765"))

# LLM mood words to the eight states and six expressions of the contract.
MOOD_STATE = {
    "calm": "IDLE", "idle": "IDLE", "neutral": "IDLE",
    "walking": "WALKING", "moving": "WALKING", "pacing": "WALKING",
    "listening": "LISTENING", "thinking": "LISTENING",
    "speaking": "SPEAKING", "talking": "SPEAKING",
    "excited": "EXCITED", "happy": "EXCITED", "joy": "LAUGHING", "laughing": "LAUGHING",
    "angry": "ANGRY", "furious": "ANGRY",
    "sleeping": "SLEEPING", "tired": "SLEEPING", "asleep": "SLEEPING",
}
STATE_EXPRESSION = {
    "IDLE": "sly_smirk", "WALKING": "bored", "LISTENING": "bored",
    "SPEAKING": "sly_smirk", "EXCITED": "manic_pink", "ANGRY": "angry_soot",
    "LAUGHING": "manic_pink", "SLEEPING": "sad_downturned",
}
PERSONA_EXPRESSION = {"deadpool": "manic_pink", "skeptic": "bored", "lateral": "manic_pink", "architect": "sly_smirk"}


def one_sentence(text: str) -> str:
    """The strict one-sentence cap (section 14.3): in code, not in the prompt."""
    first = re.split(r"(?<=[.!?])\s", (text or "").strip())[0] if text else ""
    return first[:137] + "..." if len(first) > 140 else first


class MoodIn(BaseModel):
    """What the brain or the agent sends: a mood line, not a full event."""
    mood: str = Field(default="calm", description="calm|walking|listening|speaking|excited|angry|laughing|sleeping")
    persona: PersonaId = "architect"
    intensity: float = Field(default=0.5, ge=0.0, le=1.0)
    audio_level: float = Field(default=0.0, ge=0.0, le=1.0)
    caption: str = ""
    watch_summary: str = ""
    state: str | None = None          # when the caller already knows the exact state
    expression: str | None = None


def event_from_mood(body: MoodIn) -> AvatarEvent:
    state = (body.state or MOOD_STATE.get(body.mood.strip().lower(), "IDLE")).upper()
    if state not in ("IDLE", "WALKING", "LISTENING", "SPEAKING", "EXCITED", "ANGRY", "LAUGHING", "SLEEPING"):
        state = "IDLE"
    expression = body.expression or STATE_EXPRESSION[state]
    if body.persona == "deadpool" and not body.expression:
        expression = "manic_pink"                      # its signature look, whatever it feels
    if expression not in ("sly_smirk", "bored", "angry_soot", "manic_pink", "scream_rage", "sad_downturned"):
        expression = STATE_EXPRESSION[state]
    summary = body.watch_summary or body.caption
    if body.persona == "deadpool":
        summary = one_sentence(summary)          # never more than one sentence on the watch
    return AvatarEvent(state=state, expression=expression, persona=body.persona,
                       intensity=body.intensity, audio_level=body.audio_level,
                       caption=body.caption, watch_summary=summary[:140])


class Router:
    def __init__(self):
        self.clients: set[WebSocket] = set()
        self.last: dict = event_from_mood(MoodIn()).model_dump()

    async def join(self, ws: WebSocket):
        await ws.accept()
        self.clients.add(ws)
        await ws.send_text(json.dumps({"type": "avatar.event", "payload": self.last}))   # resume point

    def leave(self, ws: WebSocket):
        self.clients.discard(ws)

    async def publish(self, event: AvatarEvent):
        self.last = event.model_dump()
        dead = []
        for ws in self.clients:
            try:
                await ws.send_text(json.dumps({"type": "avatar.event", "payload": self.last}))
            except Exception:
                dead.append(ws)
        for ws in dead:
            self.leave(ws)


router = Router()


async def avatar_ws(ws: WebSocket):
    await router.join(ws)
    try:
        while True:
            message = await ws.receive_text()          # clients may send {"type":"ping"}
            if json.loads(message or "{}").get("type") == "ping":
                await ws.send_text(json.dumps({"type": "pong"}))
    except (WebSocketDisconnect, Exception):
        router.leave(ws)


async def post_event(request):
    body = MoodIn(**(await request.json()))
    await router.publish(event_from_mood(body))
    return JSONResponse({"ok": True, "event": router.last})


async def get_state(request):
    return JSONResponse(router.last)


app = Starlette(routes=[
    WebSocketRoute("/avatar", avatar_ws),
    Route("/internal/v1/avatar/event", post_event, methods=["POST"]),
    Route("/internal/v1/avatar/state", get_state, methods=["GET"]),
])


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host=HOST, port=PORT, log_level="warning")
