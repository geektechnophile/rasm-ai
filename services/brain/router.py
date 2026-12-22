"""Decides how a message is answered and builds its prompt. It never calls the LLM itself.

Sprint 1 always answers as plain JARVIS in the fast lane. The personas and the Boardroom follow in Sprint 2.
"""
import functools, re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import yaml

from common.contracts import ToolChoice, flat_schema
from common.errors import Fault
from common.util import tokens

PLAIN = "Reply in plain spoken sentences. No headings unless the user asks for a document."
SHARE = {"principles": 200, "memory": 850, "recent": 750}      # how the changing parts divide their room (section 9.3)
SPEAKER = {"idea": "the user's idea", "you": "the user said", "jarvis": "you answered"}

# Glass-Wall: the only actions a model may ever choose (section 8.5). Each one reads or writes JARVIS's own memory.
# There is no shell, web, email, file or device tool here, so there is none to misuse. Sprint 4 builds the code behind them.
TOOLS = frozenset("""
    search_memory get_thread list_goals list_stale_ideas get_principles
    link_items create_thread tag_seed set_seed_status write_draft log_progress save_briefing save_debate_pack
    ask_persona schedule_checkin send_nudge propose_change finish
""".split())


@dataclass
class Route:
    persona: str
    lane: str
    device: str
    style: str                 # how to answer; stands right before the message
    max_tokens: int
    temperature: float = 0.7


def route(device, mood, cfg):
    """On the watch: one sentence. For a tired or scattered user: short and calm. Otherwise: whatever suits the device."""
    styles, limit = _personas("style.yaml"), cfg["chat"]["max_answer_tokens"]
    if device != "watch" and mood in styles["energy"]:
        return Route("jarvis", "fast", device, f"{PLAIN} {styles['energy'][mood]}", min(limit[device], limit["phone"]))
    return Route("jarvis", "fast", device, f"{PLAIN} {styles['device'][device]}", limit[device])


def budgets(text, plan, cfg):
    """Tokens for each changing part of the prompt. A long message takes room from the others."""
    fixed = tokens(_personas("shared.md")) + tokens(plan.style) + tokens(text) + 100       # 100 = date and chat markers
    most = cfg["models"]["day"]["num_ctx"] - plan.max_tokens - 300                         # 300 = our count is an estimate
    if fixed + 300 > most:
        raise Fault("E_TOO_LARGE", f"This message is too long: about {tokens(text)} tokens, and "
                                   f"{most - 300 - fixed + tokens(text)} fit. Split it, or save it as an idea.")
    room = min(max(cfg["chat"]["fast_prompt_tokens"] - fixed, 600), most - fixed)
    return {part: room * share // sum(SHARE.values()) for part, share in SHARE.items()}


def build_prompt(text, plan, context, now=None):
    """Rules and memory first, then the conversation, then date and style, then the message."""
    now = now or datetime.now().astimezone()
    return [{"role": "system", "content": _personas("shared.md") + "\n\n" + _memory(context)},
            *({"role": m["role"], "content": m["text"]} for m in context["recent"]),
            {"role": "system", "content": f"Now: {now:%A}, {_day(now)}, {now:%H:%M}. {plan.style}"},
            {"role": "user", "content": text}]


def _memory(context):
    lines = []
    for title, items in (("Principles and past decisions", context["principles"]),
                         ("Notes and earlier conversations", context["memory"])):
        lines += [title + ":"] * bool(items)
        for i in items:
            # Without line breaks and "<", a note cannot close this block or pretend to be a new one.
            words = " ".join(i["text"].split()).replace("<", "‹")
            lines.append(f"- {_day(datetime.fromisoformat(i['at']).astimezone())}, {SPEAKER.get(i['kind'], i['kind'])}: {words}")
    if not context["complete"]:
        lines.append("(Only part of the memory could be searched just now. Say so if the user asks about the past.)")
    return "<memory>\n" + ("\n".join(lines) or "Nothing stored matches this message.") + "\n</memory>"


def tool_format(allowed):
    """Schema for "pick one tool". The model can only answer with one of these names."""
    if not allowed or set(allowed) - TOOLS:
        raise Fault("E_BLOCKED", f"Not on the tool list: {', '.join(sorted(set(allowed or ['nothing']) - TOOLS))}")
    schema = flat_schema(ToolChoice)
    schema["properties"]["tool"] = {"type": "string", "enum": sorted(allowed)}
    return schema


def first_sentence(text):
    """For the watch. A full stop only counts if a new sentence or the end follows, so "e.g." and "3.5" are safe."""
    text = " ".join(text.split())
    found = re.match(r".+?[.!?…]+[\"'”’)]*(?=\s+[\"'“‘(]?[^\Wa-z_]|$)", text)
    return found.group() if found else text


def cut(text, limit):
    return text if len(text) <= limit else text[:limit - 1].rsplit(" ", 1)[0].rstrip(" ,;:") + "…"


def _day(d):
    return f"{d.day} {d:%B %Y}"


@functools.cache
def _personas(name):
    text = Path(__file__).with_name("personas").joinpath(name).read_text(encoding="utf-8").strip()
    return yaml.safe_load(text) if name.endswith(".yaml") else text
