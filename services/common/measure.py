"""Measurement report for Sprint 1: how fast does the first word come, and is the prompt size right for this laptop?

It holds one long conversation, so that memory and history fill the prompt as they do in real use, and forgets it at the end.
"""
import statistics, time

from common.config import config
from common.errors import Fault

TARGET = 2.5                      # seconds to the first word, for 95 of 100 prompts (exit gate of Sprint 1)
FILL = 12                         # prompts that only fill the conversation and are not counted
THOUGHTS = [
    "I keep going back and forth about the invoice app. On one hand I want accounts and sharing, because two shop owners asked "
    "for it. On the other hand every extra screen makes it slower to build, and I promised a first version by the end of January. "
    "Right now I lean towards one screen, one file on disk, and nothing else until somebody pays for it.",
    "The running plan is not working. I planned four long runs a week and did one. When I look at the weeks that went well, they "
    "all had short runs right after work, with the shoes already in the bag. So maybe the distance is not the problem at all, and "
    "the real question is what happens in the ten minutes after I close the laptop.",
    "Meera liked the pitch, but she kept asking who will look after the data. I did not have a good answer. I could say that "
    "everything stays on the shop's own computer, which is true, but then backups become their problem. Maybe the honest offer is "
    "a monthly visit where I check the backup and collect complaints at the same time.",
    "I read half of the negotiation book again. The part that stuck is to name the uncomfortable thing first, before the other "
    "side does. For the salary talk that would be the missed deadline in October. It feels wrong to start with my own mistake, "
    "but it might take the air out of it, and then we can talk about what I shipped since then.",
    "The garden failed again and I think I know why. I water when I have time, not when the plants need it, so they get too much "
    "on Sunday and nothing until Thursday. A drip line with a timer costs less than the plants I replace every year. The same "
    "pattern shows up in how I answer messages, now that I think about it.",
    "For the podcast about failed startups I have a list of eight guests and no recording. What stops me is the first call, not "
    "the equipment. A smaller start would be to record one friend who closed his company, without publishing it, just to find out "
    "whether the conversation is interesting enough to listen to for half an hour.",
    "My sleep is bad on the days when I work after ten. I know this, and I still do it, because the evening is the only quiet "
    "time. The alternative would be to start at six and stop at nine in the evening. I tried that for one week in spring and it "
    "worked, until a release went wrong and I fell back into the old rhythm.",
    "I said yes to three things this week that I did not want to do. A review, a talk, and helping with a move. None of them is "
    "big, but together they eat the whole weekend. I would like a rule that is simple enough to use while somebody is standing in "
    "front of me and waiting for an answer.",
]
QUESTIONS = ["What am I missing?", "What would you do first?", "Does this fit with what I said before?", "Which part is the weakest?",
             "What is the smallest next step?", "Is this really the problem?", "What would change your mind?"]


def measure(client, count=100):
    """Prints the report. Returns True if the speed goal is reached."""
    config_now = config()["chat"]["fast_prompt_tokens"]
    first, stats = [], []
    try:
        for n in range(FILL + count):
            text = f"{THOUGHTS[n % len(THOUGHTS)]} {QUESTIONS[n % len(QUESTIONS)]} Answer in one or two sentences."
            started, word = time.perf_counter(), None
            for part in client.stream(text):
                if part["type"] == "text" and word is None:
                    word = time.perf_counter() - started
            if n >= FILL:
                first.append(word)
                stats.append(part["stats"])
                print(f"\r{len(first)} of {count} prompts", end="", flush=True)
        fit = client.call("GET", "/v1/status")["loaded"]
    finally:
        print("\r" + " " * 40 + "\r", end="")
        if client.session:
            try:
                client.call("POST", "/v1/memory/forget", {"kind": "conversation", "id": client.session})
            except Fault as e:
                print(f"The test conversation could not be removed: {e.message}\n")
    text, passed = report(first, stats, fit, config_now)
    print(text)
    return passed


def report(first, stats, fit, config_now):
    median = lambda key: statistics.median(s[key] for s in stats)
    in_time = sum(f < TARGET for f in first)
    p95 = sorted(first)[max(0, round(0.95 * len(first)) - 1)]
    # Tokens per second until the first word, for the slowest 5%. Everything before the first word counts, except the search.
    rate = sorted(s["prompt_tokens"] / max(f - s["search_ms"] / 1000, 0.01) for f, s in zip(first, stats))[len(first) // 20]
    best = max(1200, min(6000, int(rate * (TARGET - 0.2 - max(s["search_ms"] for s in stats) / 1000)) // 100 * 100))
    fast, complete = in_time >= 0.95 * len(first), sum(s["memory_complete"] for s in stats)
    on_gpu = bool(fit) and all(m["size_vram"] >= m["size"] for m in fit)
    advice = (f"Set `chat.fast_prompt_tokens` to {best}." if not fast and best < config_now else
              f"Keep `chat.fast_prompt_tokens` at {config_now}." + (f" There is room for up to {best}." if best > config_now else ""))
    verdict = lambda good: "pass" if good else "**FAIL**"
    rows = [("First word under 2.5 s", f"{in_time} of {len(first)} prompts", "95 of 100", verdict(fast)),
            ("First word, slowest 5% start at", f"{p95:.2f} s", "2.5 s", ""),
            ("Qdrant answered", f"{complete} of {len(stats)} prompts", "all", verdict(complete == len(stats))),
            ("Memory search", f"{median('search_ms'):.0f} ms", "", ""),
            ("Prompt size", f"{median('prompt_tokens'):.0f} tokens", f"{config_now}", ""),
            ("Prompt speed", f"{median('prompt_speed'):.0f} tokens/s", "", ""),
            ("Answer speed", f"{median('answer_speed'):.0f} tokens/s", "", "")]
    for m in fit or []:
        share = 100 * m["size_vram"] / m["size"]
        rows.append((f"`{m['name']}` on the GPU", f"{share:.0f}% of {m['size'] / 1e9:.1f} GB", "100%", verdict(share >= 100)))
    table = "\n".join(f"| {' | '.join(r)} |" for r in [("Measured", "Result", "Target", ""), (":--",) * 4, *rows])
    return f"{table}\n\n{advice}", fast and on_gpu and complete == len(stats)
