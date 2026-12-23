"""One GPU, one queue, you first. No other code may start an LLM call.

Priority 0 = you are waiting, 1 = a new idea needs its card, 2 = small background jobs, 3 = Dream Cycle.
"""
import asyncio, heapq, itertools, logging, time
from collections import deque
from dataclasses import dataclass, field

from brain.ollama import ModelFault
from common.errors import Fault

log = logging.getLogger("jarvis")


@dataclass
class Call:
    messages: list                        # an empty list only loads the model
    priority: int = 0
    role: str = "day"                     # an entry of "models" in jarvis.yaml: day, night or small
    temperature: float = 0.7
    max_tokens: int = 700                 # generated tokens, thinking included
    seconds: float = 120                  # time limit once it runs; waiting in the queue does not count
    format: dict | None = None            # JSON schema for structured replies


@dataclass
class Answer:
    text: str
    model: str
    finished: bool                        # False = it was cut off at max_tokens
    prompt_tokens: int
    prompt_speed: float                   # tokens per second, without the part Ollama had cached
    answer_tokens: int
    answer_speed: float


@dataclass(order=True)
class _Ticket:
    priority: int
    number: int
    turn: asyncio.Event = field(default_factory=asyncio.Event, compare=False)
    deadline: object = field(default=None, compare=False)
    pushed_out: bool = field(default=False, compare=False)


class LLMQueue:
    def __init__(self, ollama, models, breaker):
        self.ollama, self.models, self.breaker = ollama, models, breaker
        self.waiting, self.count, self.running = [], itertools.count(), None
        self.failures, self.open_until = deque(), 0

    async def run(self, call, on_text=None):
        """Waits its turn, then returns the Answer. on_text gets each piece as it arrives."""
        self._check_breaker()
        me = _Ticket(call.priority, next(self.count))
        heapq.heappush(self.waiting, me)
        if call.priority == 0 and self.running and self.running.priority > 0:
            self.running.pushed_out = True
            if self.running.deadline:
                self.running.deadline.reschedule(asyncio.get_running_loop().time())      # stops it right now
        self._next()
        try:
            await me.turn.wait()
        except asyncio.CancelledError:
            if self.running is me:
                self.running = None
                self._next()
            else:
                self.waiting.remove(me)
                heapq.heapify(self.waiting)
            raise
        try:
            async with asyncio.timeout(0 if me.pushed_out else call.seconds) as me.deadline:
                return await self._call(call, on_text)
        except TimeoutError:
            if me.pushed_out:
                raise Fault("E_BUSY", "Stopped, because the user needs the model.") from None
            raise ModelFault(f"The model did not finish within {call.seconds:.0f} seconds.") from None
        finally:
            self.running = None
            self._next()

    def _next(self):
        if self.running is None and self.waiting:
            self.running = heapq.heappop(self.waiting)
            self.running.turn.set()

    async def _call(self, call, on_text):
        self._check_breaker()                       # it may have opened while this call was waiting
        said_something = False

        def pass_on(piece):
            nonlocal said_something
            said_something = True
            if on_text:
                on_text(piece)
        try:
            try:
                return await self._ask(call, await self._ready(call.role), pass_on)
            except ModelFault as e:
                if e.kind != "memory" or said_something:
                    raise
                log.warning("model: out of GPU memory, trying %s", self.models["small"]["name"])
                return await self._ask(call, await self._switch_to(self.models["small"]), pass_on)
        except ModelFault as e:
            if e.kind != "too_long":                # a long prompt says nothing about Ollama's health
                self._count_failure()
            raise

    async def _ready(self, role):
        """Returns the model for this call, loaded. If the day model is not fully on the GPU, the small one is faster."""
        loaded = {m["name"] for m in await self.ollama.loaded()}
        model, small = self.models[role], self.models["small"]
        if role == "day" and small["name"] in loaded:
            return small                            # stays until Ollama unloads it, then the day model gets a new try
        if loaded != {model["name"]}:
            await self._switch_to(model)
            if role == "day" and any(m["size_vram"] < m["size"] for m in await self.ollama.loaded()):
                log.warning("model: %s is not fully on the GPU, using %s", model["name"], small["name"])
                return await self._switch_to(small)
        return model

    async def _switch_to(self, model):
        await self.ollama.unload_all()              # never two models on 8 GB
        await self.ollama.chat({"model": model["name"], "messages": [], "options": {"num_ctx": model["num_ctx"]}})
        return model

    async def _ask(self, call, model, on_text):
        options = {"num_ctx": model["num_ctx"], "temperature": call.temperature, "num_predict": call.max_tokens}
        if call.format:
            options["presence_penalty"] = 0         # structured replies quote the user, and must be free to repeat words
        text, end = await self.ollama.chat({
            "model": model["name"], "think": model["think"], "messages": call.messages, "options": options,
            **({"format": call.format} if call.format else {})}, on_text)
        prompt, answer = end.get("prompt_eval_count", 0), end.get("eval_count", 0)
        return Answer(text, model["name"], end.get("done_reason") != "length",
                      prompt, _speed(prompt - (end.get("prompt_eval_cached_count") or 0), end.get("prompt_eval_duration")),
                      answer, _speed(answer, end.get("eval_duration")))

    # ----- if Ollama keeps failing, leave it alone for a while -----
    def _check_breaker(self):
        if (wait := self.open_until - time.monotonic()) > 0:
            raise Fault("E_MODEL", f"The language model keeps failing. Next try in {max(1, round(wait / 60))} min.")

    def _count_failure(self):
        at = time.monotonic()
        self.failures.append(at)
        while self.failures[0] < at - self.breaker["window_seconds"]:
            self.failures.popleft()
        if len(self.failures) >= self.breaker["failures"]:
            self.failures.clear()
            self.open_until = at + self.breaker["open_seconds"]
            log.error("model: %d failures, pausing for %d s", self.breaker["failures"], self.breaker["open_seconds"])


def _speed(count, nanoseconds):
    return round(count / (nanoseconds / 1e9), 1) if count > 0 and nanoseconds else 0.0
