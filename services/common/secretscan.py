"""Fails if a cloud key or a banned package is present. Runs in every Python service at start-up and in CI."""
import os, re, sys
from importlib.metadata import distributions
from pathlib import Path

KEYS = re.compile(r"sk-[A-Za-z0-9_-]{20,}|gh[pousr]_[A-Za-z0-9]{30,}|github_pat_\w{30,}|AKIA[0-9A-Z]{16}"
                  r"|AIza[\w-]{30,}|xox[abprs]-[\w-]{10,}|hf_[A-Za-z0-9]{30,}|ya29\.[\w-]{20,}"
                  r"|-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----")
NAMES = re.compile(r"(OPENAI|ANTHROPIC|GEMINI|GOOGLE|AWS|AZURE|SUPABASE|SLACK|GITHUB|HF|LANGSMITH|LANGCHAIN|TWILIO|SMTP)"
                   r"\w*(KEY|TOKEN|SECRET|PASSWORD)$")
BANNED = {"uvloop",   # bypasses netguard.py
          "openai", "anthropic", "google-genai", "google-generativeai", "google-api-python-client", "boto3",
          "supabase", "firebase-admin", "slack-sdk", "twilio", "sendgrid", "stripe", "paho-mqtt", "homeassistant-api"}


def scan(folders, env=os.environ):
    found = [f"env {k}" for k, v in env.items() if v and (NAMES.search(k) or KEYS.search(v))]
    names = {(d.metadata["Name"] or "").lower().replace("_", "-") for d in distributions()}
    found += [f"package {n}" for n in sorted(names & BANNED)]
    for folder in folders:
        for f in Path(folder).rglob("*"):
            if f.is_file() and f.stat().st_size < 2_000_000 and KEYS.search(f.read_text(errors="ignore")):
                found.append(f"file {f}")
    return found


if __name__ == "__main__":
    hits = scan(sys.argv[1:] or ["/app", "/config"])
    print("CLEAN" if not hits else "FOUND: " + ", ".join(hits))
    sys.exit(bool(hits))
