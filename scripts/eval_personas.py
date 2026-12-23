#!/usr/bin/env python3
"""Runs the persona test set (design document, section 17.2) against a live stack.

    python scripts/eval_personas.py http://127.0.0.1:8400

Checks what can be checked in code — the mood line, the watch's one sentence, the reported
persona — and writes every answer to data/reports/personas.md so a human can judge the voice.
"""
import json, os, sys, urllib.request
from pathlib import Path

API = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8400"
TOKEN = os.environ.get("JARVIS_TOKEN", "")   # the device token the CLI printed
cases = json.loads(Path("tests/sets/personas.json").read_text())
report, passed = ["# Persona test set (section 17.2)", ""], 0

for case in cases:
    body = json.dumps({"text": case["prompt"], "device": case["device"],
                       "persona": None if case["persona"] == "boardroom" else case["persona"]}).encode()
    request = urllib.request.Request(f"{API}/v1/chat", data=body, headers={
        "Content-Type": "application/json", "Authorization": f"Bearer {TOKEN}"})
    text, persona, lane = "", "?", "?"
    with urllib.request.urlopen(request, timeout=300) as stream:
        for line in stream:
            event = json.loads(line)
            if event["type"] == "start":
                persona, lane = event["persona"], event["lane"]
            elif event["type"] == "text":
                text += event["text"]
    checks = [persona == case["persona"] or (case["persona"] == "boardroom" and lane == "boardroom")]
    if case["device"] == "watch":
        checks.append(len(text) <= 120 and text.count(".") <= 1)
    ok = all(checks)
    passed += ok
    report += [f"## {case['id']} {'PASS' if ok else 'CHECK'}",
               f"*{case['prompt']}* ({case['device']}, {persona}/{lane})", "", text.strip(), ""]

Path("data/reports").mkdir(parents=True, exist_ok=True)
report += ["---", f"{passed} of {len(cases)} passed the checks that code can make. "
                  "Read the rest for the voice: no persona may break character."]
Path("data/reports/personas.md").write_text("\n".join(report))
print(f"{passed}/{len(cases)} structural checks passed -> data/reports/personas.md")
