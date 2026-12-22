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


class FakeOllama:
    """`replies` are used one after the other, then "Hello there." A reply can be a text or an error to raise."""
    def __init__(self):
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
        reply = self.replies.pop(0) if self.replies else "Hello there."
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
