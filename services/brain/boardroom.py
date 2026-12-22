"""The Boardroom of One: three silent critiques, then one answer (section 9.1).

The three critics never reach the user. Each one returns a checked Critique (contracts.py);
the synthesis sees them all and answers in JARVIS's own voice. Everything runs on the one
queue, at the user's priority, because the user is waiting.
"""
import functools, json
from pathlib import Path

import yaml

from common.contracts import Critique, flat_schema
from common.errors import Fault

PERSONAS = ("architect", "skeptic", "lateral")
TEMPERATURE = {"architect": 0.7, "skeptic": 0.7, "lateral": 0.9, "deadpool": 0.9, "jarvis": 0.7}  # 0.2 is for critiques


@functools.cache
def prompt(name):
    return (Path(__file__).parent / "personas" / f"{name}.md").read_text(encoding="utf-8").strip()


@functools.cache
def style_yaml():
    return yaml.safe_load((Path(__file__).parent / "personas" / "style.yaml").read_text(encoding="utf-8"))


def critique_messages(name, text, memory_block):
    return [{"role": "system", "content": prompt("shared") + "\n\n" + memory_block},
            {"role": "system", "content": prompt(name)},
            {"role": "user", "content": text}]


def synthesis_critiques(critiques):
    """The three judgments, as one block for the final answer."""
    lines = []
    for name, critique in critiques:
        lines.append(f"- {name}: {critique['point']} (why: {critique['why']}, severity {critique['severity']}/5)")
    return "Private critiques of the user's idea:\n" + "\n".join(lines)


async def run(queue, calls, validate):
    """Runs a list of (name, Call) on the queue in order. Returns [(name, validated dict)]."""
    done = []
    for name, call in calls:
        done.append((name, await validate(call, Critique, name)))
    return done


def format_for(model):
    return flat_schema(model)


def broken(problem, name):
    return Fault("E_MODEL", f"The {name} critique was broken twice. {problem}"[:300])
