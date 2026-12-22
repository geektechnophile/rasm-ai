"""The brain service: chat with the user, and the one LLM queue for every other service."""
import asyncio, contextlib, json, logging, os, re, time
from dataclasses import asdict
from typing import Annotated, Literal

import httpx
from fastapi import Header, WebSocket, WebSocketDisconnect
from fastapi.responses import StreamingResponse
from pydantic import Field, ValidationError

from brain import boardroom
from brain.expressions import MoodStripper, face


def _avatar_push(persona, mood, state_name):
    """Tell the avatar router what the face just did (fire and forget, section 12b)."""
    import threading

    def go():
        try:
            import httpx
            httpx.post(os.environ.get("AVATAR_EVENT_URL", "http://avatar:8765/internal/v1/avatar/event"),
                       json={"mood": state_name, "persona": persona, "intensity": 0.6},
                       timeout=0.8)
        except Exception:
            pass                                    # the avatar resting is never worth a chat error

    threading.Thread(target=go, daemon=True).start()
from brain.llm_queue import Call, LLMQueue
from brain.ollama import Ollama
from brain.router import build_prompt, budgets, cut, first_sentence, route, tool_format
from common import contracts as c
from common.config import config
from common.errors import Fault, fault_from
from common.service import make_app
from common.util import now, tokens

log = logging.getLogger("jarvis")
REPLIES = {r.__name__: r for r in (c.Critique, c.ToolChoice, c.Reflection, c.ProgressItems, c.SeedCard, c.LinkVerdict,
                                   c.QuestionPack, c.ContradictionVerdict)}
Personas = Literal["jarvis", "architect", "skeptic", "lateral", "deadpool", "boardroom"]
# Only a message that sounds like progress is worth one extra model call (section 10.4).
DECIDE_WORDS = re.compile(
    r"\b(decid|principle|always|never|should|believe|promise|commit|choose|choice|rule|"
    r"i (think|want|plan) (we|to)|from now on|no more)\w*", re.I)

PROGRESS_WORDS = re.compile(r"\b(won|finished|shipped|done|completed|launched|released|started|"
                            r"working on|built|made progress|blocked|stuck|habit|every day|every week)\b", re.I)
PROGRESS_PROMPT = (
    "You find progress in one message from the user. Reply with JSON: an items list of at most 6 entries. "
    "Each item has kind (win, blocker, open_loop or habit), domain (personal or professional), text "
    "(one short line, under 200 characters), goal_hint (what goal this may serve, or null), quote "
    "(exactly the words from the message that prove it, copied character for character) and confidence "
    "(0 to 1). Only copy quotes that appear in the message exactly. If the message shows no progress, "
    "reply with an empty items list.")


class ChatIn(c.M):
    text: Annotated[str, Field(min_length=1, max_length=40_000, pattern=r"\S")]
    session_id: str | None = None                  # leave it out to start a new conversation
    device: c.Device = "laptop"
    persona: Personas | None = None                # name one, or "boardroom" to force the debate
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


class Broker:
    """One WebSocket channel to every open desktop app (section 15)."""
    def __init__(self):
        self.listeners, self.state = set(), {"expression": {"type": "state.expression", "payload": None}}

    def join(self):
        queue = asyncio.Queue(maxsize=50)
        self.listeners.add(queue)
        return queue

    def leave(self, queue):
        self.listeners.discard(queue)

    def publish(self, event):
        for queue in list(self.listeners):
            with contextlib.suppress(asyncio.QueueFull):
                queue.put_nowait(event)


def create_app(ollama_url=None, memory_url=None):
    cfg = config()
    ollama = Ollama(ollama_url or os.environ.get("OLLAMA_URL", "http://ollama:11434"))
    memory = httpx.AsyncClient(base_url=memory_url or os.environ.get("MEMORY_URL", "http://memory:8000"), timeout=30,
                               trust_env=False)
    queue = LLMQueue(ollama, cfg["models"], cfg["agent"]["breaker"])
    running, broker, energy_hold = set(), Broker(), {}
    host_report = {"last": None, "last_message_at": None}
    agent = httpx.AsyncClient(base_url=os.environ.get("AGENT_URL", "http://agent:8000"), timeout=3)

    async def ask_agent(path, body):
        """The agent answers or nothing happens; it is never in the way of an answer."""
        try:
            r = await agent.post(f"/internal/v1/{path}", json=body)
            return r.json() if r.is_success else {}
        except httpx.HTTPError:
            return {}

    async def ask_memory(path, body):
        try:
            r = await memory.post(f"/internal/v1/{path}", json=body)
        except httpx.HTTPError as e:
            raise Fault("E_BUSY", "The memory service is not answering. Try again in a moment.") from e
        if r.is_error:
            raise fault_from(r)
        return r.json()

    async def checked(call, model, who, spent=None):
        """One structured reply, checked against its class, with one retry that carries the problem."""
        problem = ""
        for _ in range(2):
            answer = await queue.run(call)
            if spent is not None:
                spent.append(answer.answer_tokens)
            try:
                return model.model_validate_json(answer.text).model_dump()
            except ValueError as e:                # pydantic's ValidationError is a ValueError too
                problem = "; ".join(f"{'.'.join(map(str, x['loc']))}: {x['msg']}" for x in e.errors()) \
                    if isinstance(e, ValidationError) else str(e)
            call = Call(call.messages + [{"role": "assistant", "content": answer.text},
                                         {"role": "user", "content": f"That was not valid. {problem}. "
                                                                     "Reply again with only the corrected JSON."}],
                        call.priority, call.role, call.temperature, call.max_tokens, call.seconds, call.format)
        raise Fault("E_MODEL", f"The model gave a broken reply twice ({who}). {problem}"[:300])

    def show(state_name, persona, mood=None):
        """The face, to every open desktop app, within one frame."""
        expression, style = face(persona, mood, state_name)
        event = {"type": "state.expression", "at": now(), "payload": {**style, **expression.model_dump()}}
        broker.state["expression"] = event
        _avatar_push(persona, mood, state_name)         # the Jinx avatar follows the same face
        broker.publish(event)

    @contextlib.asynccontextmanager
    async def lifespan(_):
        async def warm_up():                       # so that the first message does not wait for the model to load
            try:
                await queue.run(Call([], seconds=300))
            except Fault as e:
                log.warning("model: not loaded yet. %s", e.message)
        loading = asyncio.create_task(warm_up())
        show("locked", "jarvis")
        yield
        for task in (loading, *running):
            task.cancel()
        await asyncio.gather(loading, *running, return_exceptions=True)
        await ollama.http.aclose()
        await memory.aclose()

    app = make_app("brain", health=lambda: {"unlocked": True}, lifespan=lifespan)
    app.state.queue = queue

    @app.post("/v1/chat")
    async def chat(body: ChatIn, authorization: Annotated[str, Header()] = ""):
        """Streams one JSON object per line: start, then mood and text pieces, then end (or error)."""
        started = time.perf_counter()
        host_report["last_message_at"] = now()          # background jobs wait two minutes (8.2)
        key = body.session_id or "new"
        mood = body.energy_state.mood_hint if body.energy_state else None
        held = energy_hold.setdefault(key, {"mood": None, "streak": 0, "effective": None})
        if mood == held["mood"]:
            held["streak"] += 1
        else:
            held.update(mood=mood, streak=1)
        if held["streak"] >= cfg["energy"]["hold_utterances"]:      # twice in a row before the style changes
            held["effective"] = mood
        pre = route(body.device, held["effective"], cfg, persona=body.persona, text=body.text)
        context = await ask_memory("turn", {
            "token": authorization.removeprefix("Bearer "), "budget": budgets(body.text, pre, cfg),
            **body.model_dump(exclude_none=True, exclude={"persona"})})
        if key == "new" and context.get("session_id"):     # this turn named the session; the hold follows it
            energy_hold[context["session_id"]] = energy_hold.pop(key)
        # Section 9.2, rule 4 beats rule 5: an idea that goes in circles gets Deadpool, not a debate.
        plan = route(body.device, held["effective"], cfg,
                     persona=body.persona, text=body.text, circular=bool(context.get("circular")))
        searched = time.perf_counter()
        show("thinking", plan.persona)             # within 0.3 s of the request: the face thinks
        lines, said, first_word = asyncio.Queue(), [], []

        async def note_progress(text):
            """Section 10.4: the LLM proposes, the memory code decides. Never breaks the answer."""
            try:
                call = Call([{"role": "system", "content": PROGRESS_PROMPT}, {"role": "user", "content": text}],
                            2, temperature=0.2, max_tokens=200, seconds=60,
                            format=c.flat_schema(c.ProgressItems))
                made = await queue.run(call)
                items = c.ProgressItems.model_validate_json(made.text).items
                if items:
                    await ask_memory("progress", {
                        "text": text, "message_id": context["message_id"],
                        "items": [i.model_dump() for i in items],
                        "seed_ids": [i["id"] for i in context["memory"]]})
            except Exception as e:
                log.warning("progress: nothing noted (%s)", type(e).__name__)

        async def save():
            if text := "".join(said).strip():
                said.clear()
                await ask_memory("messages", {"session_id": context["session_id"], "text": text, "persona": plan.persona})

        async def answer():
            mood = [None]
            try:
                critiques = await _debate(queue, plan, body.text, context) if plan.lane == "boardroom" else ()
                pushbacks = []
                if DECIDE_WORDS.search(body.text):
                    try:
                        hits = await ask_agent("check", {"text": body.text, "subject_type": "message",
                                                         "subject_id": context["message_id"]})
                        pushbacks = [p["pushback"] for p in hits.get("pushback", []) if p.get("pushback")]
                    except Exception:
                        pushbacks = []
                call = Call(build_prompt(body.text, plan, context, critiques=critiques), 0,
                            temperature=plan.temperature, max_tokens=plan.max_tokens)
                if pushbacks:
                    call.messages.insert(1, {"role": "system", "content":
                        "JARVIS already checked this against the owner's own principles. Begin with this "
                        "sentence, exactly as written, then answer: " + " ".join(pushbacks)})
                stripper = MoodStripper()

                def seen():
                    first_word or first_word.append(time.perf_counter())

                def emit(value):
                    seen()
                    said.append(value)
                    if plan.device != "watch":
                        lines.put_nowait({"type": "text", "text": value})

                def pieces(piece):
                    for kind, value in stripper.feed(piece):
                        if kind == "mood":
                            mood[0] = value
                            lines.put_nowait({"type": "mood", "mood": value})
                            show("speaking", plan.persona, value)
                        else:
                            emit(value)

                result = await queue.run(call, pieces)
                for kind, value in stripper.close():
                    if kind == "text":
                        emit(value)
                if plan.device == "watch":
                    said[:] = [await one_sentence("".join(said))]
                text = "".join(said).strip()
                if not text:
                    raise Fault("E_MODEL", "The model gave an empty answer. Please try again.")
                await save()
                if PROGRESS_WORDS.search(body.text):
                    await note_progress(body.text)
                expression, style = face(plan.persona, mood[0], "idle")
                response = c.PersonaResponse(
                    persona=plan.persona, device_tier=plan.device, text=text, expression_state=expression,
                    source_ids=[i["id"] for i in context["principles"] + context["memory"]])
                stats = asdict(result)
                del stats["text"]
                lines.put_nowait({"type": "end", "response": response.model_dump(), "style": style, "stats": {
                    **stats, "prompt_tokens_estimated": sum(tokens(m["content"]) + 5 for m in call.messages),
                    "search_ms": round((searched - started) * 1000), "first_word_ms": round((first_word[0] - started) * 1000),
                    "memory_complete": context["complete"]}})
            except Fault as e:
                lines.put_nowait({"type": "error", **e.body()})
            except Exception as e:
                log.exception("brain crashed")
                lines.put_nowait({"type": "error", **Fault("E_INTERNAL", "The brain hit an unexpected error.").body()})
            finally:                               # also after a stop: what was already said stays in the conversation
                with contextlib.suppress(Fault):
                    await save()
                show("idle", plan.persona, mood[0])

        async def one_sentence(text):
            text, limit = first_sentence(text), cfg["chat"]["watch_max_chars"]
            if len(text) > limit:                  # ask once for a shorter one, then cut
                again = await queue.run(Call([{"role": "user", "content":
                    f"Say this in one sentence of at most {limit - 20} characters. Reply with only that sentence.\n\n{text}"},
                    ], max_tokens=60))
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
                yield _line({"type": "start", "session_id": context["session_id"], "persona": plan.persona,
                             "lane": plan.lane})
                while True:
                    yield _line(line)
                    if line["type"] in ("end", "error"):
                        return
                    line = await lines.get()
            finally:
                task.cancel()                      # the user closed the connection: stop the model. No effect when done
        return StreamingResponse(stream(), media_type="application/x-ndjson")

    async def _debate(queue, plan, text, context):
        """Three silent critiques, checked and retried once (sections 9.1 and 9.4)."""
        from brain.router import _memory
        done = []
        for name in boardroom.PERSONAS:
            call = Call(boardroom.critique_messages(name, text, _memory(context)), 0, temperature=0.2, max_tokens=220,
                        seconds=40, format=boardroom.format_for(c.Critique))
            done.append((name, await checked(call, c.Critique, name)))
        return done

    @app.get("/v1/status")
    async def status(authorization: Annotated[str, Header()] = ""):
        """Which model is loaded and how much of it is on the GPU."""
        await ask_memory("auth", { "token": authorization.removeprefix("Bearer ")})
        loaded = [{k: m.get(k) for k in ("name", "size", "size_vram", "context_length")} for m in await ollama.loaded()]
        return {"day_model": cfg["models"]["day"]["name"], "loaded": loaded, "waiting": len(queue.waiting)}

    @app.websocket("/v1/events")
    async def events(ws: WebSocket):
        """Live channel: the face listens here, the desktop app reports here (section 15)."""
        await ws.accept()
        inbox = broker.join()

        async def push():
            while True:
                await ws.send_json(await inbox.get())

        sender = asyncio.create_task(push())
        try:
            await ws.send_json(broker.state["expression"] or {"type": "state.expression", "payload": None})
            await ws.send_json({"type": "model.status", "payload": {"day_model": cfg["models"]["day"]["name"]}})
            while True:
                message = await ws.receive_json()
                if message.get("type") == "host.heartbeat":
                    try:
                        report = c.HostReport(**message.get("payload", {}))
                        host_report["last"] = report.model_dump()
                        await ask_agent("host", {**report.model_dump(),
                                                 "last_message_at": host_report["last_message_at"]})
                    except ValueError:
                        log.warning("events: bad heartbeat")
                elif message.get("type") == "ping":
                    await ws.send_json({"type": "pong"})
        except (WebSocketDisconnect, RuntimeError):
            pass
        finally:
            sender.cancel()
            broker.leave(inbox)

    @app.get("/internal/v1/host")
    async def host():
        """The last report from the desktop app. The host guard reads it (section 8.4)."""
        return {**(host_report["last"] or {}), "last_message_at": host_report["last_message_at"]}

    @app.post("/internal/v1/events")
    async def internal_events(event: dict):
        """Services push their live events here; every open desktop app hears them (section 15)."""
        broker.publish(event)
        return {"ok": True}

    @app.post("/internal/v1/llm")
    async def llm(body: LLMIn):
        """The only way for other services to use the model. Structured replies are checked, with one retry."""
        reply = REPLIES.get(body.out)
        if body.out and not reply:
            raise Fault("E_VALIDATION", f"out: unknown class {body.out}")
        if (body.out == "ToolChoice") != (body.tools is not None):
            raise Fault("E_VALIDATION", "tools: needed for ToolChoice, and only there")
        schema = tool_format(body.tools) if body.tools is not None else c.flat_schema(reply) if reply else None
        messages = [m.model_dump() for m in body.messages]
        call = Call(messages, body.priority, body.role, 0.2 if reply else 0.7, body.max_tokens, body.seconds, schema)
        if not reply:
            a = await queue.run(call)
            return {"text": a.text, "model": a.model, "answer_tokens": a.answer_tokens, "finished": a.finished}
        spent = []
        data = await checked(call, reply, body.out, spent)
        if body.tools and data["tool"] not in body.tools:
            raise Fault("E_MODEL", f"The model chose {data['tool']}, which is not allowed here.")
        return {"data": data, "answer_tokens": sum(spent), "finished": True}

    return app


def _line(data):
    return json.dumps(data, ensure_ascii=False) + "\n"
