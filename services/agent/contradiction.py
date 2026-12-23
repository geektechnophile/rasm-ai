"""The contradiction detector (section 8.7) and the Deadpool review (section 8.2).

The pipeline is five fixed steps: the 8 closest principles at 0.45, the LLM judges each
pair, code keeps only "contradicts" at 0.70 with both quotes real, JARVIS answers with the
date and the owner's exact words, and the owner chooses. The same pair is never raised
twice unless the principle changes — the UNIQUE constraint in `contradictions` is the rule.
"""
import json

KEEP_CLOSEST = 8
MIN_SIMILARITY = 0.45
MIN_CONFIDENCE = 0.70

JUDGE = [
    {"role": "system",
     "content": "You compare one statement with one principle of the same person. Decide: "
                "contradicts, tension, consistent or unrelated. Quote exactly: quote_new from the "
                "statement and quote_old from the principle, word for word, and explain in one sentence."},
]

PUSHBACK = "On {date} you wrote '{quote_old}'. This does the opposite. What changed?"


def _date_of(valid_from):
    from datetime import datetime
    try:
        return datetime.fromisoformat(str(valid_from).replace("Z", "+00:00")).strftime("%-d %B %Y")
    except Exception:
        return str(valid_from)[:10]


def find_pairs(store, statement):
    """Step 1: the 8 closest principles at 0.45 similarity, from memory's own embedder."""
    return store.similar(statement, ("principles",), MIN_SIMILARITY, KEEP_CLOSEST)


def judge_pair(llm, statement, principle):
    """Step 2: the LLM judges one pair; code checks its quotes afterwards (step 3)."""
    verdict = llm.ask(JUDGE + [{"role": "user",
                                "content": f"<note>Statement:\n{statement}\n\nPrinciple:\n{principle}</note>"}],
                      out="ContradictionVerdict", max_tokens=300)
    return verdict if isinstance(verdict, dict) else None


def _quoted(quote, source):
    return bool(quote) and quote.strip() in source


def check(store, llm, events, statement, *, subject_type="message", subject_id=None):
    """One statement through all five steps. Returns the pushbacks JARVIS should say."""
    pairs = find_pairs(store, statement)
    raised = []
    for pair in pairs:
        principle = dict(pair)
        verdict = judge_pair(llm, statement, principle.get("text", ""))
        if not verdict or verdict.get("relation") != "contradicts":
            continue
        confidence = float(verdict.get("confidence") or 0.0)
        if confidence < MIN_CONFIDENCE:
            continue
        quote_new, quote_old = verdict.get("quote_new", ""), verdict.get("quote_old", "")
        if not _quoted(quote_new, statement) or not _quoted(quote_old, principle.get("text", "")):
            continue                                   # code checks that quotes are real
        info = {p["id"]: p for p in (store.principles() or [])}.get(principle["id"], {})
        row = store.contradiction_put(subject_type=subject_type, subject_id=subject_id or "",
                                      principle_id=principle["id"],
                                      principle_version=info.get("version", 1),
                                      quote_new=quote_new, quote_old=quote_old, confidence=confidence)
        if not row or row.get("raised") is False:
            continue                                   # the same pair is never raised twice
        pushback = PUSHBACK.format(date=_date_of(info.get("valid_from", "")), quote_old=quote_old)
        raised.append({"contradiction": row, "pushback": pushback,
                       "explanation": verdict.get("explanation", "")})
        events.emit("contradiction.raised", {"contradiction": row, "pushback": pushback})
    return raised


def decide(store, contradiction_id, choice, *, principle_id=None, statement=None):
    """The owner chooses (section 8.7, step 5): keep the principle, update it (a new version is
    added, the old one stays), make an exception, or dismiss."""
    if choice == "update":
        if statement and principle_id:
            store.apply("principle_save", id=principle_id, statement=statement)   # a new version
        store.contradiction_resolve(contradiction_id, "updated")
        return {"state": "updated"}
    state = {"keep": "kept", "exception": "exception", "dismiss": "dismissed"}[choice]
    store.contradiction_resolve(contradiction_id, state)
    return {"state": state}


# ---------- the Deadpool review (section 8.2: going in circles) ----------
CIRCULAR = [
    {"role": "system",
     "content": "You are Deadpool, the accountability coach of section 13. The owner keeps coming "
                "back to an idea without starting it. Give ONE concrete next step (the smallest "
                "version, with a date), and at most one G-rated jab. Never punch down, never "
                "medicalise, never mock an effort."},
]


def deadpool_review(llm, idea_text):
    body = llm.ask(CIRCULAR + [{"role": "user", "content": f"<note>Kept circling this: {idea_text}</note>"}],
                   max_tokens=200)
    return (body or "").strip()[:400]
