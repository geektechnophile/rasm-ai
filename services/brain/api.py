"""The brain service: chat with the user, and the one LLM queue for every other service."""
import asyncio, contextlib, json, logging, os, time
from dataclasses import asdict
from typing import Annotated, Literal

import httpx
from fastapi import Header
from fastapi.responses import StreamingResponse
from pydantic import Field, ValidationError

from brain.llm_queue import Call, LLMQueue
from brain.ollama import Ollama
from brain.router import build_prompt, budgets, cut, first_sentence, route, tool_format
from common import contracts as c
from common.config import config
from common.errors import Fault, fault_from
from common.service import make_app
from common.util import tokens

log = logging.getLogger("jarvis")
CALM_FACE = c.ExpressionState(eyes="neutral", ears="idle", nose="neutral", lips="rest")      # Sprint 2 brings it to life
REPLIES = {r.__name__: r for r in (c.Critique, c.ToolChoice, c.Reflection, c.ProgressItems, c.SeedCard, c.LinkVerdict,
                                   c.QuestionPack, c.ContradictionVerdict)}


class ChatIn(c.M):
    text: Annotated[str, Field(min_length=1, max_length=40_000, pattern=r"\S")]
    session_id: str | None = None                  # leave it out to start a new conversation
    device: c.Device = "laptop"
    energy_state: c.EnergyState | None = None


class Message(c.M):
    role: Literal["system", "user", "assistant"]
    content: str


class LLMIn(c.M):
    """A background call from another service."""
    messages: Annotated[list[Message], Field(min_length=1)]
    priority: Literal[1, 2, 3]                     # 0 belongs to the user
    out: str | None = None                         # class in contracts.py that the reply must match; None = plain text
    tools: list[str] | None = None                 # only for out="ToolChoice": what the model may choose from
    role: Literal["day", "night"] = "day"
    max_tokens: Annotated[int, Field(ge=1, le=8000)] = 700
    seconds: Annotated[float, Field(gt=0, le=900)] = 120


def create_app(ollama_url=None, memory_url=None):
    cfg = config()
    ollama = Ollama(ollama_url or os.environ.get("OLLAMA_URL", "http://ollama:11434"))
    memory = httpx.AsyncClient(base_url=memory_url or os.environ.get("MEMORY_URL", "http://memory:8000"), timeout=30,
                               trust_env=False)
    queue = LLMQueue(ollama, cfg["models"], cfg["agent"]["breaker"])
    running = set()                                # keeps a reference, so that Python does not drop a running task

    async def ask_memory(path, body):
        try:
            r = await memory.post(f"/internal/v1/{path}", json=body)
        except httpx.HTTPError as e:
            raise Fault("E_BUSY", "The memory service is not answering. Try again in a moment.") from e
        if r.is_error:
            raise fault_from(r)
        return r.json()

    @contextlib.asynccontextmanager
    async def lifespan(_):
        async def warm_up():                       # so that the first message does not wait for the model to load
            try:
                await queue.run(Call([], seconds=300))
            except Fault as e:
                log.warning("model: not loaded yet. %s", e.message)
        loading = asyncio.create_task(warm_up())
        yield
        for task in (loading, *running):
            task.cancel()
        await asyncio.gather(loading, *running, return_exceptions=True)
        await ollama.http.aclose()
        await memory.aclose()

    app = make_app("brain", lifespan=lifespan)
    app.state.queue = queue

    @app.post("/v1/chat")
    async def chat(body: ChatIn, authorization: Annotated[str, Header()] = ""):
        """Streams one JSON object per line: start, then text pieces, then end (or error)."""
        started = time.perf_counter()
        plan = route(body.device, body.energy_state and body.energy_state.mood_hint, cfg)
        context = await ask_memory("turn", {
            "token": authorization.removeprefix("Bearer "), "budget": budgets(body.text, plan, cfg),
            **body.model_dump(exclude_none=True)})
        searched = time.perf_counter()
        call = Call(build_prompt(body.text, plan, context), 0, temperature=plan.temperature, max_tokens=plan.max_tokens)
        lines, said, first_word = asyncio.Queue(), [], []

        def on_text(piece):
            first_word or first_word.append(time.perf_counter())
            said.append(piece)
            if plan.device != "watch":             # the watch gets its one sentence at the end
                lines.put_nowait({"type": "text", "text": piece})

        async def save():
            if text := "".join(said).strip():
                said.clear()
                await ask_memory("messages", {"session_id": context["session_id"], "text": text, "persona": plan.persona})

        async def answer():
            try:
                result = await queue.run(call, on_text)
                if plan.device == "watch":
                    said[:] = [await one_sentence("".join(said))]
                text = "".join(said).strip()
                if not text:
                    raise Fault("E_MODEL", "The model gave an empty answer. Please try again.")
                await save()
                response = c.PersonaResponse(
                    persona=plan.persona, device_tier=plan.device, text=text, expression_state=CALM_FACE,
                    source_ids=[i["id"] for i in context["principles"] + context["memory"]])
                stats = asdict(result)
                del stats["text"]
                lines.put_nowait({"type": "end", "response": response.model_dump(), "stats": {
                    **stats, "prompt_tokens_estimated": sum(tokens(m["content"]) + 5 for m in call.messages),
                    "search_ms": round((searched - started) * 1000), "first_word_ms": round((first_word[0] - started) * 1000),
                    "memory_complete": context["complete"]}})
            except Fault as e:
                lines.put_nowait({"type": "error", **e.body()})
            except Exception as e:
                log.error("brain crashed: %s", type(e).__name__)
                lines.put_nowait({"type": "error", **Fault("E_INTERNAL", "The brain hit an unexpected error.").body()})
            finally:                               # also after a stop: what was already said stays in the conversation
                with contextlib.suppress(Fault):
                    await save()

        async def one_sentence(text):
            text, limit = first_sentence(text), cfg["chat"]["watch_max_chars"]
            if len(text) > limit:                  # ask once for a shorter one, then cut
                again = await queue.run(Call([{"role": "user", "content":
                    f"Say this in one sentence of at most {limit - 20} characters. Reply with only that sentence.\n\n{text}"}],
                    max_tokens=60))
                text = cut(first_sentence(again.text) or text, limit)
            return text

        task = asyncio.create_task(answer())
        running.add(task)
        task.add_done_callback(running.discard)
        try:
            line = await lines.get()               # wait for the first word, so that a failure still gets its own status
        except asyncio.CancelledError:
            task.cancel()
            raise
        if line["type"] == "error":
            raise Fault(line["error"]["code"], line["error"]["message"])

        async def stream():
            nonlocal line
            try:
                yield _line({"type": "start", "session_id": context["session_id"]})
                while True:
                    yield _line(line)
                    if line["type"] != "text":
                        return
                    line = await lines.get()
            finally:
                task.cancel()                      # the user closed the connection: stop the model. No effect when done
        return StreamingResponse(stream(), media_type="application/x-ndjson")

    @app.get("/v1/status")
    async def status(authorization: Annotated[str, Header()] = ""):
        """Which model is loaded and how much of it is on the GPU."""
        await ask_memory("auth", {"token": authorization.removeprefix("Bearer ")})
        loaded = [{k: m.get(k) for k in ("name", "size", "size_vram", "context_length")} for m in await ollama.loaded()]
        return {"day_model": cfg["models"]["day"]["name"], "loaded": loaded, "waiting": len(queue.waiting)}

    @app.post("/internal/v1/llm")
    async def llm(body: LLMIn):
        """The only way for other services to use the model. Structured replies are checked, with one retry."""
        reply = REPLIES.get(body.out)
        if body.out and not reply:
            raise Fault("E_VALIDATION", f"out: unknown class {body.out}")
        if (body.out == "ToolChoice") != (body.tools is not None):
            raise Fault("E_VALIDATION", "tools: needed for ToolChoice, and only there")
        schema = tool_format(body.tools) if body.tools is not None else c.flat_schema(reply) if reply else None
        messages, used = [m.model_dump() for m in body.messages], 0
        for _ in range(2):
            a = await queue.run(Call(messages, body.priority, body.role, 0.2 if reply else 0.7, body.max_tokens, body.seconds, schema))
            used += a.answer_tokens
            if not reply:
                return {"text": a.text, "model": a.model, "answer_tokens": used, "finished": a.finished}
            try:
                data = reply.model_validate_json(a.text).model_dump()
                if body.tools and data["tool"] not in body.tools:
                    raise ValueError(f"tool: must be one of {', '.join(body.tools)}")
                return {"data": data, "model": a.model, "answer_tokens": used, "finished": True}
            except ValueError as e:                # pydantic's ValidationError is a ValueError too
                problem = "; ".join(f"{'.'.join(map(str, x['loc']))}: {x['msg']}" for x in e.errors()) \
                    if isinstance(e, ValidationError) else str(e)
            messages += [{"role": "assistant", "content": a.text},
                         {"role": "user", "content": f"That was not valid. {problem}. Reply again with only the corrected JSON."}]
        raise Fault("E_MODEL", f"The model gave a broken reply twice. {problem}"[:300])

    return app


def _line(data):
    return json.dumps(data, ensure_ascii=False) + "\n"
