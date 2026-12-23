"""The local avatar backend: the Jinx UI's WebSocket contract, answered by the local LLM.

It speaks the protocol of clients/desktop-ui/docs/BACKEND_CONTRACT.md at
ws://<laptop>:8765/avatar — session, conversation, transcript, one speech message per
sentence, replyEnd — and never the hardcoded replies of the demo backend. Replies come
from the local model through the brain (POST /internal/v1/llm); when the voice service
answers, each sentence gets real audio served from this same process. Nothing here
calls the internet.

UI to backend: hello, userText, userSpeechStart, userSpeechEnd, cancel, playback, clearData.
Brain to backend: POST /internal/v1/avatar/event (mood/persona/intensity) -> emotion events.
Run: python services/avatar_router.py           (or in the JARVIS compose stack)
"""
import asyncio
import json
import os
import re
import time
import uuid

import httpx
from pydantic import BaseModel, Field
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route, WebSocketRoute
from starlette.websockets import WebSocket, WebSocketDisconnect

HOST = os.environ.get("AVATAR_HOST", "0.0.0.0")
PORT = int(os.environ.get("AVATAR_PORT", "8765"))
BRAIN = os.environ.get("BRAIN_URL", "http://brain:8000")
VOICE = os.environ.get("VOICE_URL", "http://voice:8000")

EMOTIONS = ("neutral", "happy", "sad", "excited", "angry", "confused", "laughing")
MOOD_EMOTION = {"calm": "neutral", "idle": "neutral", "speaking": "neutral", "thinking": "confused",
                "walking": "neutral", "listening": "neutral", "excited": "excited", "happy": "happy",
                "joy": "laughing", "laughing": "laughing", "angry": "angry", "furious": "angry",
                "sleeping": "sad", "tired": "sad", "sad": "sad"}
PERSONA_LINE = {"architect": "You are Jinx, the architect persona: precise, dry, constructive.",
                "skeptic": "You are Jinx, the skeptic persona: careful, questioning, honest.",
                "lateral": "You are Jinx, the lateral persona: playful, associative, surprising.",
                "deadpool": "You are Jinx, the deadpool persona: sarcastic and funny, but still helpful."}


def one_sentence(text: str) -> str:
    first = re.split(r"(?<=[.!?])\s", (text or "").strip())[0] if text else ""
    return first[:137] + "..." if len(first) > 140 else first


def sentences(text: str):
    parts = [p.strip() for p in re.split(r"(?<=[.!?])\s+", (text or "").strip()) if p.strip()]
    return parts or (["..."] if text else [])


class MoodIn(BaseModel):
    """What the brain pushes after each face change."""
    mood: str = "calm"
    persona: str = "architect"
    intensity: float = Field(default=0.5, ge=0.0, le=1.0)
    caption: str = ""


class Session:
    def __init__(self, ws, sid):
        self.ws, self.sid, self.seq = ws, sid, 0
        self.cancelled: set[str] = set()

    async def send(self, kind, payload):
        self.seq += 1
        await self.ws.send_text(json.dumps({
            "v": 1, "sessionId": self.sid, "seq": self.seq, "ts": int(time.time() * 1000),
            "type": kind, "payload": payload}))


class Router:
    def __init__(self):
        self.sessions: set[Session] = set()
        self.mood = MoodIn()
        self.audio: dict[str, bytes] = {}
        self.http = httpx.AsyncClient(timeout=30)

    async def broadcast(self, kind, payload):
        for s in list(self.sessions):
            try:
                await s.send(kind, payload)
            except Exception:
                self.sessions.discard(s)

    def emotion(self) -> str:
        return MOOD_EMOTION.get(self.mood.mood.strip().lower(), "neutral")

    async def llm_reply(self, text: str, persona: str) -> str:
        """One local model call per turn — the dynamic behavior (no canned lines)."""
        system = PERSONA_LINE.get(persona, PERSONA_LINE["architect"]) + \
            " Answer in one to three short sentences, spoken aloud. No lists."
        r = await self.http.post(f"{BRAIN}/internal/v1/llm", json={
            "messages": [{"role": "user", "content": f"{system}\n\n{text}"}],
            "role": "day", "priority": 2, "max_tokens": 220})
        r.raise_for_status()
        return (r.json().get("text") or "").strip() or "Say that again?"

    async def speak(self, sentence: str):
        """Real audio from the local voice service when it is up; captions only otherwise."""
        try:
            r = await self.http.post(f"{VOICE}/v1/voice/speak", json={"text": sentence})
            if r.status_code == 200 and r.headers.get("content-type", "").startswith("audio"):
                aid = uuid.uuid4().hex
                self.audio[aid] = r.content
                return f"http://127.0.0.1:{PORT}/audio/{aid}.wav", len(r.content) / (2 * 16000)
        except Exception:
            pass
        return None, max(0.6, len(sentence) * 0.055)

    async def answer(self, s: Session, text: str):
        rid = "r" + uuid.uuid4().hex[:8]
        await s.send("conversation", {"state": "thinking"})
        try:
            reply = await self.llm_reply(text, self.mood.persona)
        except Exception:
            await s.send("error", {"code": "E_MODEL", "message": "The local model is not answering.",
                                   "recoverable": True})
            await s.send("conversation", {"state": "idle"})
            return
        emotion = self.emotion() if self.emotion() in EMOTIONS else "neutral"
        for i, part in enumerate(sentences(reply)):
            if rid in s.cancelled or "__all__" in s.cancelled:
                break
            if self.mood.persona == "deadpool":
                part = one_sentence(part)          # the cap, in code
            url, dur = await self.speak(part)
            await s.send("speech", {"replyId": rid, "index": i, "text": part, "audioUrl": url,
                                    "duration": round(dur, 2), "visemes": [], "words": [],
                                    "emotion": emotion, "intensity": self.mood.intensity})
        s.cancelled.discard(rid)
        await s.send("replyEnd", {"replyId": rid, "cancelled": False})
        await s.send("conversation", {"state": "idle"})


router = Router()


async def avatar_ws(ws: WebSocket):
    await ws.accept()
    s = Session(ws, uuid.uuid4().hex[:10])
    router.sessions.add(s)
    await s.send("session", {"conversation": "idle", "posture": "standing",
                             "emotion": router.emotion() if router.emotion() in EMOTIONS else "neutral",
                             "brain": "local"})
    try:
        while True:
            raw = await ws.receive_text()
            try:
                m = json.loads(raw)
            except ValueError:
                continue
            kind = m.get("type")
            if kind == "hello":
                await s.send("session", {"conversation": "idle", "posture": "standing",
                                         "emotion": "neutral", "brain": "local"})
            elif kind == "userText":
                text = str(m.get("text", ""))[:2000]
                if text.strip():
                    await s.send("transcript", {"text": text, "final": True})
                    asyncio.create_task(router.answer(s, text))
            elif kind == "userSpeechStart":
                await s.send("conversation", {"state": "listening"})
            elif kind == "userSpeechEnd":
                await s.send("conversation", {"state": "thinking"})
            elif kind == "cancel":
                s.cancelled |= {p for p in re.findall(r"r[0-9a-f]{8}", json.dumps(m))}
                s.cancelled.add("__all__")
            elif kind == "clearData":
                s.cancelled.clear()
    except (WebSocketDisconnect, Exception):
        router.sessions.discard(s)


async def post_event(request: Request):
    """The brain's face/mood bridge: the same stream the UI listens to."""
    body = MoodIn(**(await request.json()))
    router.mood = body
    emotion = MOOD_EMOTION.get(body.mood.strip().lower(), "neutral")
    await router.broadcast("emotion", {"emotion": emotion, "intensity": body.intensity})
    if body.caption:
        await router.broadcast("transcript", {"text": body.caption, "final": True})
    return JSONResponse({"ok": True, "emotion": emotion})


async def get_state(_: Request):
    return JSONResponse({"mood": router.mood.model_dump(), "sessions": len(router.sessions)})


async def get_audio(request: Request):
    data = router.audio.get(request.path_params["id"])
    return Response(content=data, media_type="audio/wav") if data else JSONResponse({"error": "gone"}, 404)


app = Starlette(routes=[
    WebSocketRoute("/avatar", avatar_ws),
    Route("/internal/v1/avatar/event", post_event, methods=["POST"]),
    Route("/internal/v1/avatar/state", get_state, methods=["GET"]),
    Route("/audio/{id}.wav", get_audio, methods=["GET"]),
])


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host=HOST, port=PORT, log_level="warning")
