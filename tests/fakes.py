"""Stand-ins for Ollama, Qdrant and the embedding model. They speak the same HTTP, so no test needs a GPU or a download."""
import asyncio, json, math, re, threading, time, zlib

import uvicorn
from starlette.applications import Starlette
from starlette.responses import JSONResponse, StreamingResponse
from starlette.routing import Route


class Server:
    """Runs an ASGI app on a free local port, in a thread."""
    def __init__(self, app):
        self.server = uvicorn.Server(uvicorn.Config(app, port=0, log_level="error", loop="asyncio"))
        self.thread = threading.Thread(target=self.server.run, daemon=True)
        self.thread.start()
        while not self.server.started:
            time.sleep(0.01)
        self.url = f"http://127.0.0.1:{self.server.servers[0].sockets[0].getsockname()[1]}"

    def stop(self):
        self.server.should_exit = True
        self.server.force_exit = True
        self.thread.join(5)


def fake_embed(texts, dim=384):
    """Texts that share words get similar vectors. Good enough to test everything around the real model."""
    out = []
    for text in texts:
        v = [0.0] * dim
        for word in re.findall(r"\w+", text.lower()):
            v[zlib.crc32(word[:5].encode()) % dim] += 1
        size = math.sqrt(sum(x * x for x in v)) or 1
        out.append([x / size for x in v])
    return out


class FakeQdrant:
    def __init__(self, key=""):
        self.key, self.data, self.down, self.calls = key, {}, False, []
        self.app = Starlette(routes=[Route("/{path:path}", self.handle, methods=["GET", "PUT", "POST", "DELETE"])])

    async def handle(self, request):
        body = await request.json() if await request.body() else {}
        path = request.url.path.strip("/").split("/")
        self.calls.append((request.method, request.url.path, body))
        if self.down:
            return JSONResponse({"status": {"error": "down"}}, 503)
        if request.headers.get("api-key", "") != self.key:
            return JSONResponse({"status": {"error": "Unauthorized"}}, 401)
        name, rest, points = path[1], "/".join(path[2:]), self.data.get(path[1], {}).get("points")
        if request.method == "PUT" and not rest:
            self.data[name] = {"vectors": body["vectors"], "points": {}}
            return self.ok(True)
        if points is None:
            return JSONResponse({"status": {"error": f"Not found: Collection `{name}` doesn't exist!"}}, 404)
        if request.method == "DELETE":
            return self.ok(bool(self.data.pop(name)))
        if request.method == "GET":
            return self.ok({"status": "green", "config": {"params": {"vectors": self.data[name]["vectors"]}}})
        if rest == "points" and request.method == "PUT":
            points.update({p["id"]: p for p in body["points"]})
            return self.ok({"operation_id": 1, "status": "completed"})
        if rest == "points/delete":
            for p in body["points"]:
                points.pop(p, None)
            return self.ok({"operation_id": 1, "status": "completed"})
        if rest == "points/scroll":
            ids = sorted(points)
            start = ids.index(body["offset"]) if "offset" in body else 0
            page = ids[start:start + body["limit"]]
            return self.ok({"points": [{"id": i} for i in page],
                            "next_page_offset": ids[start + len(page)] if start + len(page) < len(ids) else None})
        if rest == "points/query":
            scored = [{"id": p["id"], "version": 1, "payload": p["payload"],
                       "score": sum(a * b for a, b in zip(p["vector"], body["query"]))} for p in points.values()]
            scored = sorted((s for s in scored if s["score"] >= body["score_threshold"]), key=lambda s: -s["score"])
            return self.ok({"points": scored[:body["limit"]]})
        return JSONResponse({"status": {"error": "unknown path"}}, 404)

    @staticmethod
    def ok(result):
        return JSONResponse({"result": result, "status": "ok", "time": 0.0})


SMART_REPLIES = {
    "deadpool": "mood: smirk\nShip the tiny version, word. Do the boring two screens first, then the fun part. "
                "Yes, I know there are fourteen parts. This merc speaks from experience: the small one actually ships.",
    "architect": "mood: thoughtful\nMake it concrete: one SQLite table for the invoices, one screen that adds one. "
                 "Ship that first. Bring the second shop only after the first one runs a week.",
    "skeptic": "mood: thoughtful\nBefore anything: what would make this fail? Probably the edge cases nobody wrote down. "
               "Fix that list first, then build the simple version and keep it only if it survives.",
    "lateral": "mood: surprised\nWhat if the invoice app is not an app, but a weekly email that writes itself? "
               "Try the smallest strange version first: it may beat the big one.",
    "jarvis": "mood: smile\nStart with the smallest version that does the job, and put a date on it. "
              "I wrote the idea down; bring me the trade-off when you want the Boardroom.",
}


def contract_reply(body):
    """A stand-in that speaks the checked contracts: progress items, seed cards, the works.

    It answers what the schema asks for and nothing else, so the checked-retry loop is quiet.
    """
    import json as _json
    import re as _re
    props = set((body.get("format") or {}).get("properties", {}))
    text = next((m["content"] for m in reversed(body.get("messages", [])) if m["role"] == "user"), "")
    text = _re.sub(r"</?note>", "", text).strip()
    if "items" in props:
        return extraction_reply(body["messages"])
    if "expected" in props:
        return _json.dumps({"tool": "search_memory", "reason": "look for what is already known",
                            "expected": "ideas and notes about it"})
    if "goal_met" in props:
        return _json.dumps({"goal_met": True, "problem": None, "lesson": ""})
    if "quote_new" in props:
        return _json.dumps({"relation": "consistent", "confidence": 0.1,
                            "quote_new": text[:40] or "a", "quote_old": text[:40] or "b",
                            "explanation": "the demo judge sees no conflict"})
    if "questions" in props:
        return _json.dumps({"questions": ["What is the goal?", "What blocks it?", "What is the smallest step?",
                                          "What would we cut?", "How would we measure it?"]})
    if "related" in props:
        return _json.dumps({"related": True, "reason": "the same goal or method", "confidence": 0.8})
    if "idea" in props and "title" in props:
        sentence = next(iter(_re.split(r"[.!?]", text)), "An idea")[:60]
        return _json.dumps({"title": sentence or "An idea", "domain": "professional", "tags": [],
                            "idea": text[:300] or sentence, "why_it_matters": None,
                            "open_questions": [], "next_step": "Time the smallest step."})
    return _json.dumps({"value": text[:80] or "ok"})


def extraction_reply(messages):
    """A stand-in for the progress extraction: wins, from sentences that say so.

    The quote is exactly what the message says, because the engine drops anything else.
    """
    import json as _json
    import re as _re
    text = next((m["content"] for m in reversed(messages) if m["role"] == "user"), "")
    words = ("finished", "shipped", "done", "built", "fixed", "completed", "launched", "released")
    items = []
    for match in _re.finditer(r"[^.!?]+[.!?]", text):
        sentence = match.group(0).strip()
        if any(w in sentence.lower() for w in words):
            items.append({"kind": "win", "domain": "professional", "text": sentence.rstrip(".!"),
                          "goal_hint": "", "quote": sentence, "confidence": 0.9})
    return _json.dumps({"items": items})


def smart_reply(messages):
    """A persona-aware answer for the demo stack: the mood line first, then the persona voice.

    The persona comes from the system prompt only — what the user or an old answer says never
    changes the voice of this call."""
    everything = " ".join(m.get("content", "") for m in messages)
    system = " ".join(m.get("content", "") for m in messages if m.get("role") == "system")
    if "Say this in one sentence" in everything:
        return "Ship the tiny version first."
    # "Answer as..." marks a named persona answer; "Role:..." alone marks a silent critique call.
    if "Answer as Deadpool" in system:
        return SMART_REPLIES["deadpool"]
    if "Answer as the Skeptic" in system:
        return SMART_REPLIES["skeptic"]
    if "Answer as the Lateral Thinker" in system:
        return SMART_REPLIES["lateral"]
    if "Answer as the Architect" in system:
        return SMART_REPLIES["architect"]
    if "Role: The Architect" in system:
        return '{"point": "It will not survive the second shop.", "why": "Two shops means two price lists.", "severity": 4}'
    if "Role: The Skeptic" in system:
        return '{"point": "Nobody wrote down what happens on failure.", "why": "No error path was planned.", "severity": 3}'
    if "Role: The Lateral Thinker" in system:
        return '{"point": "Try the strange small version first.", "why": "A weekly email may beat the app.", "severity": 2}'
    return SMART_REPLIES["jarvis"]


class FakeOllama:
    """`replies` are used one after the other, then "Hello there." A reply can be a text or an error to raise."""
    def __init__(self, smart=False):
        self.smart = smart
        self.replies, self.loaded, self.prompts, self.log = [], {}, [], []
        self.pace, self.active, self.most_active, self.finished = 0.0, 0, 0, 0
        self.does_not_fit, self.no_memory, self.down = set(), set(), False
        self.crash_error = "llama runner process has terminated"
        self.app = Starlette(routes=[Route("/api/chat", self.chat, methods=["POST"]), Route("/api/ps", self.ps)])

    async def ps(self, _):
        if self.down:
            return JSONResponse({"error": "down"}, 500)
        return JSONResponse({"models": [{"name": n, "size": 6000, "context_length": 8192,
                                         "size_vram": 4000 if n in self.does_not_fit else 6000} for n in self.loaded]})

    async def chat(self, request):
        body = await request.json()
        name = body["model"]
        if self.down:
            return JSONResponse({"error": "llama runner process has terminated"}, 500)
        if body.get("keep_alive") == 0:
            self.loaded.pop(name, None)
            self.log.append(f"unload {name}")
            return JSONResponse({"done": True, "done_reason": "unload"})
        if name in self.no_memory:
            return JSONResponse({"error": "llama-server: unable to allocate CUDA0 buffer"}, 500)
        if name not in self.loaded:
            self.loaded[name] = True
            self.log.append(f"load {name}")
        if not body["messages"]:
            return JSONResponse({"done": True, "done_reason": "load"})
        self.log.append(f"chat {name}")
        self.prompts.append(body)
        if self.replies:
            reply = self.replies.pop(0)
        elif isinstance(body.get("format"), dict):
            reply = contract_reply(body)                # the checked contracts of sections 8 and 10.4
        elif self.smart:
            reply = smart_reply(body["messages"])
        else:
            reply = "Hello there."
        if isinstance(reply, dict):
            return JSONResponse(reply, 400)
        return StreamingResponse(self.stream(reply), media_type="application/x-ndjson")

    async def stream(self, reply):
        self.active += 1
        self.most_active = max(self.most_active, self.active)
        try:
            words = re.findall(r"\s*\S+", reply)
            for word in words:
                await asyncio.sleep(self.pace)
                if word.strip() == "!!crash":
                    yield json.dumps({"error": self.crash_error}) + "\n"
                    return
                yield json.dumps({"message": {"role": "assistant", "content": word}, "done": False}) + "\n"
            yield json.dumps({"message": {"role": "assistant", "content": ""}, "done": True, "done_reason": "stop",
                              "prompt_eval_count": 100, "prompt_eval_cached_count": 20, "prompt_eval_duration": 100_000_000,
                              "eval_count": len(words), "eval_duration": 50_000_000}) + "\n"
            self.finished += 1
        finally:
            self.active -= 1


class FakeSTT:
    """Speech to text without a model: one fixed sentence, or a script of them."""
    def __init__(self, text="I finished the invoice app screen today."):
        self.text, self.script = text, []

    def transcribe(self, pcm, sample_rate):
        return (self.script.pop(0) if self.script else self.text), [("today", 1.0, 1.4)]


class FakeTTS:
    """Sound without a model: one second of a quiet tone, and phoneme timings when asked."""
    def __init__(self, has_timings=True):
        self.has_timings, self.said, self.calls = has_timings, [], []

    def speak(self, text, **kw):
        import numpy as np
        self.said.append(text)
        self.calls.append((text, kw))
        if text == "boom":
            raise RuntimeError("the fake blew up")
        seconds = max(0.2, min(2.0, len(text) / 40))
        t = np.arange(int(16000 * seconds)) / 16000
        sound = (0.3 * np.sin(2 * 220 * t)).astype("<i2").tobytes()
        timings = [("h", 0.0, 0.06), ("e", 0.06, 0.14), ("l", 0.14, 0.22), ("o", 0.22, 0.4), (" ", 0.4, seconds)]
        return sound, 16000, timings if self.has_timings else None
