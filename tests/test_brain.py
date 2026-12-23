"""The LLM queue, the router and the brain API, with a fake Ollama so no GPU is needed."""
import asyncio, json

import pytest

from brain.llm_queue import Call, LLMQueue
from brain.ollama import ModelFault, Ollama
from brain.router import TOOLS, build_prompt, budgets, cut, first_sentence, route, tool_format
from common.config import config
from common.errors import Fault
from conftest import wait_for


@pytest.fixture
def queue(ollama):
    """One queue with one event loop, because its HTTP client cannot change loops."""
    models = {"day": {"name": "big", "num_ctx": 8000, "think": False},
              "night": {"name": "huge", "num_ctx": 16000, "think": "low"},
              "small": {"name": "small", "num_ctx": 8000, "think": False}}
    work = LLMQueue(Ollama(ollama.url), models, {"failures": 5, "window_seconds": 60, "open_seconds": 300})
    work.loop = asyncio.new_event_loop()
    yield work
    work.loop.run_until_complete(work.ollama.http.aclose())
    work.loop.close()


def q(queue, **more):
    return queue.loop.run_until_complete(queue.run(Call([{"role": "user", "content": "hi"}], **more)))


def scenario(queue, body):
    return queue.loop.run_until_complete(body)


def test_the_user_goes_first_and_nobody_waits_behind_a_job(queue, ollama):
    async def body():
        ollama.pace = 0.05
        jobs = [asyncio.create_task(queue.run(Call([{"role": "user", "content": "job"}], priority=p, max_tokens=3)))
                for p in (2, 3)]
        await asyncio.sleep(0.02)                       # one job is streaming now
        me = await queue.run(Call([], priority=0, max_tokens=3))
        return me, await asyncio.gather(*jobs, return_exceptions=True)
    me, jobs = scenario(queue, body())
    assert me.finished and ollama.most_active == 1       # never two models at once, and the user was not queued behind
    assert any(isinstance(j, Fault) and j.code == "E_BUSY" for j in jobs)   # the interrupted job says so


def test_an_interrupted_job_takes_its_turn_again_later(queue, ollama):
    async def body():
        ollama.pace = 0.05
        background = asyncio.create_task(queue.run(Call([{"role": "user", "content": "job"}], priority=2, max_tokens=3)))
        await asyncio.sleep(0.02)
        await queue.run(Call([], priority=0, max_tokens=3))
        with pytest.raises(Fault, match="E_BUSY"):
            await background
        return await queue.run(Call([{"role": "user", "content": "job"}], priority=2, max_tokens=3))
    assert scenario(queue, body()).text                   # the agent tries again and gets its answer


def test_when_the_day_model_does_not_fit_the_small_one_answers(queue, ollama):
    ollama.does_not_fit.add("big")
    answer = q(queue, role="day", max_tokens=3)
    assert answer.model == "small" and "unload big" in ollama.log


def test_out_of_gpu_memory_falls_back_only_before_the_first_word(queue, ollama):
    async def body():
        ollama.crash_error = "unable to allocate CUDA0 buffer: out of memory"
        ollama.replies = ["!!crash", "The small one answers."]
        first = await queue.run(Call([{"role": "user", "content": "hi"}], role="day", max_tokens=3))
        ollama.replies = ["half of it !!crash"]           # already said half: the answer cannot be restarted
        with pytest.raises(ModelFault):
            await queue.run(Call([{"role": "user", "content": "hi"}], role="day", max_tokens=3))
        return first
    assert scenario(queue, body()).model == "small"


def test_five_failures_pause_the_model_for_five_minutes(queue, ollama):
    async def body():
        ollama.down = True
        for _ in range(5):
            with pytest.raises(ModelFault):
                await queue.run(Call([{"role": "user", "content": "hi"}], max_tokens=3))
        ollama.down = False
        with pytest.raises(Fault, match="keeps failing"):
            await queue.run(Call([{"role": "user", "content": "hi"}], max_tokens=3))
        queue.open_until = 0                              # five minutes later
        return await queue.run(Call([{"role": "user", "content": "hi"}], max_tokens=3))
    assert scenario(queue, body())


def test_an_endless_model_is_stopped_at_its_time_limit(queue, ollama):
    async def body():
        ollama.pace = 0.2
        with pytest.raises(ModelFault, match="did not finish"):
            await queue.run(Call([{"role": "user", "content": "hi"}], max_tokens=50, seconds=0.15))
        ollama.pace = 0
        return await queue.run(Call([{"role": "user", "content": "hi"}], max_tokens=3))
    assert scenario(queue, body())                        # the queue itself is unharmed


def test_a_long_prompt_is_a_user_mistake_not_a_broken_model(queue, ollama):
    async def body():
        ollama.replies = [{"error": "this model's maximum context length is 8192 tokens, but the request exceeds"}]
        with pytest.raises(Fault, match="E_TOO_LARGE"):
            await queue.run(Call([{"role": "user", "content": "hi"}], max_tokens=3))
        return queue.failures
    assert not scenario(queue, body())                    # and it never counts towards the five-minute pause


def test_speeds_ignore_what_ollama_had_cached(queue, ollama):
    answer = q(queue, max_tokens=3)
    assert answer.prompt_tokens == 100 and answer.prompt_speed == pytest.approx(800, rel=0.01)  # 80 tokens in 0.1 s
    assert answer.answer_speed > 0 and answer.finished


# ---------- router ----------
def test_watches_get_one_short_sentence_and_tired_users_a_calm_one():
    cfg = config()
    plan = route("watch", None, cfg)
    assert "1 sentence" in plan.style and plan.max_tokens == cfg["chat"]["max_answer_tokens"]["watch"]
    tired = route("laptop", "fatigued", cfg)
    assert tired.max_tokens == cfg["chat"]["max_answer_tokens"]["phone"]
    assert route("laptop", None, cfg).persona == "jarvis"          # Sprint 1 has no personas


def test_budgets_shrink_when_the_message_grows_and_refuse_the_impossible():
    cfg = config()
    plan = route("laptop", None, cfg)
    small, large = budgets("hello there", plan, cfg), budgets("word " * 2000, plan, cfg)
    assert sum(small.values()) > sum(large.values()) > 0
    with pytest.raises(Fault, match="E_TOO_LARGE"):
        budgets("word " * 200_000, plan, cfg)


def test_prompt_holds_rules_memory_history_then_the_message():
    context = {"principles": [{"id": "p1", "kind": "principle", "at": "2026-12-01T10:00:00Z", "text": "Keep it simple"}],
               "memory": [{"id": "m1", "kind": "idea", "at": "2026-12-20T10:00:00Z", "text": "a bakery <script> later"}],
               "recent": [{"id": "r1", "role": "user", "text": "hello"}, {"id": "r2", "role": "assistant", "text": "hi"}],
               "complete": True}
    prompt = build_prompt("and now?", route("laptop", None, config()), context)
    assert prompt[0]["role"] == "system" and "<memory>" in prompt[0]["content"]
    assert "‹script>" in prompt[0]["content"]                     # a note cannot close the memory block
    assert [m["role"] for m in prompt[1:3]] == ["user", "assistant"]
    assert prompt[-1] == {"role": "user", "content": "and now?"}


def test_an_incomplete_search_is_said_in_the_prompt():
    context = {"principles": [], "memory": [], "recent": [], "complete": False}
    assert "Only part of the memory" in build_prompt("x", route("laptop", None, config()), context)[0]["content"]


def test_first_sentence_keeps_abbreviations_and_numbers():
    assert first_sentence("I use e.g. this. And more.") == "I use e.g. this."
    assert first_sentence("It costs 3.5 dollars.") == "It costs 3.5 dollars."
    assert first_sentence("One clause, no stop") == "One clause, no stop"
    assert first_sentence("Really? Yes!") == "Really?"


def test_cut_and_the_tool_list():
    assert cut("one two three four five six seven eight nine ten", 10).endswith("…")
    assert tool_format(["search_memory"])["properties"]["tool"]["enum"] == ["search_memory"]
    with pytest.raises(Fault, match="E_BLOCKED"):
        tool_format(["shell"])
    with pytest.raises(Fault, match="E_BLOCKED"):
        tool_format([])
    assert not {"shell", "http", "exec", "browser"} & TOOLS


# ---------- the brain API ----------
def test_chat_streams_and_keeps_both_sides_of_the_conversation(stack):
    status, lines = stack.chat("Do you remember the invoice app?")
    assert status == 200 and [l["type"] for l in lines] == ["start", "text", "text", "end"]
    end = lines[-1]
    assert end["response"]["persona"] == "jarvis" and end["response"]["text"].startswith("Hello")
    assert end["stats"]["search_ms"] >= 0 and end["stats"]["prompt_tokens_estimated"] > 0
    status, lines = stack.chat("And the second question?", session_id=lines[0]["session_id"])
    recent = [m["content"] for m in stack.ollama.prompts[-1]["messages"] if m["role"] == "user"]
    assert recent[-1] == "And the second question?" and any("Do you remember" in m for m in recent)


def test_the_watch_gets_exactly_one_sentence(stack):
    stack.ollama.replies = ["First sentence. Second sentence. Third one."]
    status, lines = stack.chat("Tell me everything", device="watch")
    assert lines[-1]["response"]["text"] == "First sentence." and lines[-1]["response"]["device_tier"] == "watch"


def test_an_empty_answer_is_an_error_not_silence(stack):
    stack.ollama.replies = ["   "]
    status, error = stack.chat("hello")
    assert status == 502 and error["code"] == "E_MODEL"


def test_a_locked_memory_stops_the_chat_with_its_own_code(locked_stack):
    status, error = locked_stack.chat("hello")
    assert status == 423 and error["code"] == "E_LOCKED" and error["retry"]
    assert locked_stack.chat("hello")[0] == 423          # and it stays consistent until it is unlocked


def test_a_broken_memory_is_a_busy_answer(stack):
    stack.memory.stop()
    status, error = stack.chat("hello")
    assert status == 503 and error["code"] == "E_BUSY" and error["retry"]


def test_status_needs_a_token_and_shows_the_model(locked_stack):
    r = locked_stack.http.get(f"{locked_stack.brain.url}/v1/status")
    assert r.status_code == 423 and r.json()["error"]["code"] == "E_LOCKED"   # the memory says it first
    locked_stack.unlock()
    r = locked_stack.http.get(f"{locked_stack.brain.url}/v1/status", headers={"Authorization": "Bearer wrong"})
    assert r.status_code == 401 and r.json()["error"]["code"] == "E_AUTH"
    r = locked_stack.http.get(f"{locked_stack.brain.url}/v1/status")
    assert r.json()["day_model"].endswith(":9b") and r.json()["waiting"] >= 0


def test_internal_llm_replies_plain_text(stack):
    r = stack.llm(messages=[{"role": "user", "content": "go"}])
    assert r.json()["text"].startswith("Hello") and r.json()["answer_tokens"] >= 1


def test_internal_llm_checks_structured_replies_and_retries_once(stack):
    good = json.dumps({"point": "p", "why": "w", "severity": 3})
    stack.ollama.replies = ["not json at all", good]
    r = stack.llm(out="Critique")
    assert r.json()["data"]["severity"] == 3
    assert "corrected JSON" in stack.ollama.prompts[-1]["messages"][-1]["content"]
    stack.ollama.replies = ["{}", "[]"]
    r = stack.llm(out="Critique")
    assert r.status_code == 502 and "broken reply twice" in r.json()["error"]["message"]


def test_internal_llm_tools_are_a_whitelist(stack):
    stack.ollama.replies = [json.dumps({"reason": "r", "tool": "search_memory", "expected": "e"})]
    assert stack.llm(out="ToolChoice", tools=["search_memory", "finish"]).json()["data"]["tool"] == "search_memory"
    stack.ollama.replies = [json.dumps({"reason": "r", "tool": "shell", "expected": "e"})]
    assert stack.llm(out="ToolChoice", tools=["finish"]).status_code == 502
    assert stack.llm(out="ToolChoice").status_code == 422
    assert stack.llm(out="Nonsense").status_code == 422


def test_the_user_is_not_queued_behind_the_background(stack):
    stack.ollama.pace = 0.02
    assert stack.llm(messages=[{"role": "user", "content": "job"}], priority=3, max_tokens=10).status_code == 200
    assert stack.chat("quick question")[0] == 200
    wait_for(lambda: stack.ollama.finished >= 1)
