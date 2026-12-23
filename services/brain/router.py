"""Decides how a message is answered and builds its prompt. It never calls the LLM itself.

Order (design document, section 9.2): a persona you named, the watch, tired or scattered,
going in circles -> Deadpool, a decision or design question -> Boardroom, otherwise plain JARVIS.
"""
import functools, re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import yaml

from brain.boardroom import PERSONAS, TEMPERATURE, prompt as persona_prompt, style_yaml, synthesis_critiques
from common.contracts import ToolChoice, flat_schema
from common.errors import Fault
from common.util import tokens

PLAIN = "Reply in plain spoken sentences. No headings unless the user asks for a document."
SHARE = {"principles": 200, "memory": 850, "recent": 750}      # fast lane (section 9.3)
SHARE_B = {"principles": 500, "memory": 2500, "recent": 2200}  # Boardroom lane, with 500 left for the critiques
SPEAKER = {"idea": "the user's idea", "you": "the user said", "jarvis": "you answered"}
NAMES = {p: re.compile(rf"\b(architect|the architect|skeptic|the skeptic|lateral|the lateral thinker|deadpool)\b",
                       re.I) for p in PERSONAS + ("deadpool",)}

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
    lane: str                 # "fast" or "boardroom"
    device: str
    style: str                # how to answer; stands right before the message
    max_tokens: int
    temperature: float = 0.7


def route(device, mood, cfg, persona=None, text="", circular=False):
    """Which voice answers, and in which lane. The first rule that matches wins (section 9.2)."""
    styles, limit = style_yaml(), cfg["chat"]["max_answer_tokens"]
    persona = _named(text) or persona                   # 1. you name one
    if persona in ("boardroom",):
        return _boardroom(device, styles, limit)
    if persona and persona != "jarvis":
        return _persona(persona, device, styles, limit)
    if device == "watch":                               # 2. the watch: one sentence, fast lane
        return Route("jarvis", "fast", device, f"{PLAIN} {styles['device'][device]}", limit[device])
    if mood in styles["energy"]:                        # 3. tired or scattered: plain JARVIS, warm and short
        return Route("jarvis", "fast", device, f"{PLAIN} {styles['energy'][mood]}", min(limit[device], limit["phone"]))
    if circular:                                        # 4. going in circles: Deadpool breaks the loop
        return _persona("deadpool", device, styles, limit)
    if _boardroom_cue(text, cfg):                       # 5. a decision or design question
        return _boardroom(device, styles, limit)
    return Route("jarvis", "fast", device, f"{PLAIN} {styles['device'][device]}", limit[device])


def _named(text):
    for name in ("deadpool", "lateral", "skeptic", "architect"):   # Deadpool's name is the loudest
        if re.search(rf"\b(the )?{name}(\b|,)", text, re.I):
            return name
    return None


def _boardroom_cue(text, cfg):
    low = f" {text.lower()} "
    return any(cue in low for cue in cfg["chat"]["boardroom_cues"])


def _persona(name, device, styles, limit):
    face_line = {"deadpool": "Answer as Deadpool, in his voice.", "skeptic": "Answer as the Skeptic.",
                 "lateral": "Answer as the Lateral Thinker.", "architect": "Answer as the Architect."}[name]
    return Route(name, "fast", device, f"{persona_prompt(name)} {face_line} {styles['device'][device]}",
                 limit[device], TEMPERATURE[name])


def _boardroom(device, styles, limit):
    return Route("jarvis", "boardroom", device,
                 f"{persona_prompt('jarvis')} {styles['device'][device]}", limit[device], 0.7)


def budgets(text, plan, cfg):
    """Tokens for each changing part of the prompt. A long message takes room from the others."""
    fixed = tokens(_shared()) + tokens(plan.style) + tokens(text) + 100     # 100 = date and chat markers
    if plan.lane == "boardroom":
        fixed += 500                                                        # the three critiques
        most = cfg["models"]["day"]["num_ctx"] - plan.max_tokens - 300
        room = min(max(cfg["chat"]["deep_prompt_tokens"] - fixed, 1200), most - fixed)
        share = SHARE_B
    else:
        most = cfg["models"]["day"]["num_ctx"] - plan.max_tokens - 300
        if fixed + 300 > most:
            raise Fault("E_TOO_LARGE", f"This message is too long: about {tokens(text)} tokens, and "
                                       f"{most - 300 - fixed + tokens(text)} fit. Split it, or save it as an idea.")
        room = min(max(cfg["chat"]["fast_prompt_tokens"] - fixed, 600), most - fixed)
        share = SHARE
    return {part: room * weight // sum(share.values()) for part, weight in share.items()}


def build_prompt(text, plan, context, now=None, critiques=()):
    """Rules and memory first, then the conversation, then date and style, then the message."""
    now = now or datetime.now().astimezone()
    return [{"role": "system", "content": _shared() + "\n\n" + _memory(context)},
            *({"role": m["role"], "content": m["text"]} for m in context["recent"]),
            {"role": "system", "content": f"Now: {now:%A}, {_day(now)}, {now:%H:%M}. {plan.style}"},
            *([{"role": "system", "content": synthesis_critiques(critiques)}] if critiques else []),
            {"role": "user", "content": text}]


def _shared():
    return persona_prompt("shared")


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
