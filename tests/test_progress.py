"""Sprint 3: the progress engine — quotes, goals, scoreboard, conflicts (section 10.4)."""
import json

from fakes import fake_embed
from memory import progress_engine


def cfg():
    from common.config import config
    return config()


def item(**kw):
    return {"kind": "win", "domain": "professional", "text": "Shipped the invoice screen",
            "goal_hint": "invoice app", "quote": "I finished the invoice app screen today",
            "confidence": 0.9, **kw}


def test_a_quoted_win_is_logged_and_an_unquotable_one_is_dropped(stack):
    stack.mem("POST", "goals", {"title": "Ship the invoice app", "domain": "professional"})
    stack.settle()
    text = "I finished the invoice app screen today and it was hard."
    with stack.memory_app.state.vault.tx() as db:
        out = progress_engine.intake(db, cfg(), fake_embed, text,
                                     [item(), item(quote="I ran a marathon", text="Ran a marathon")])
    assert [x["quote"] for x in out["logged"]] == ["I finished the invoice app screen today"]
    board = stack.mem("GET", "scoreboard").json()
    assert board["wins"]["professional"] == 1 and board["goals"][0]["wins"] == 1


def test_a_low_confidence_item_waits_for_the_dashboard_to_ask(stack):
    text = "Today I started the settings page."
    with stack.memory_app.state.vault.tx() as db:
        out = progress_engine.intake(db, cfg(), fake_embed, text,
                                     [item(confidence=0.5, quote=text, text="Started the settings page")])
    assert not out["logged"] and len(out["needs_asking"]) == 1
    pending = stack.mem("GET", "progress").json()
    assert pending[0]["quote"] == text
    assert stack.mem("POST", f"progress/{pending[0]['id']}/confirm", {"accept": True}).status_code == 200
    assert stack.mem("GET", "progress").json() == []
    assert stack.mem("GET", "scoreboard").json()["wins"]["professional"] == 1


def test_ideas_move_from_seed_to_active_to_shipped_and_then_stall(stack):
    stack.mem("POST", "ideas", {"text": "The invoice app needs a settings page"})
    stack.settle()
    with stack.memory_app.state.vault.tx() as db:
        seed = db.execute("SELECT id FROM thought_seeds").fetchone()["id"]
        progress_engine.intake(db, cfg(), fake_embed, "Working on it now.", [], seed_ids=[seed])
        assert db.execute("SELECT status FROM thought_seeds").fetchone()["status"] == "active"
        progress_engine.intake(db, cfg(), fake_embed, "All done, it shipped.", [], seed_ids=[seed])
        assert db.execute("SELECT status FROM thought_seeds").fetchone()["status"] == "shipped"
        db.execute("UPDATE thought_seeds SET status = 'active', last_touched_at = '2026-11-01T10:00:00.000Z'")
        progress_engine.sweep_stalled(db, 14)
        assert db.execute("SELECT status FROM thought_seeds").fetchone()["status"] == "stalled"
    history = stack.memory_app.state.vault.db.execute("SELECT to_status FROM status_history ORDER BY seq").fetchall()
    assert [r["to_status"] for r in history] == ["active", "shipped", "active", "stalled"]  # the trigger logs all


def test_the_three_conflict_rules_are_plain_code(stack):
    work = stack.mem("POST", "goals", {"title": "Ship the invoice app", "domain": "professional",
                                       "target_date": "2027-01-04"}).json()["id"]
    sleep = stack.mem("POST", "goals", {"title": "Sleep better", "domain": "personal"}).json()["id"]
    stack.mem("POST", "goals", {"title": "Family trip", "domain": "personal", "target_date": "2027-01-06"})
    stack.mem("POST", "goals", {"title": "Piano practice", "domain": "personal", "target_date": "2027-01-07"})
    with stack.memory_app.state.vault.tx() as db:
        for n, day in enumerate(("2026-12-16", "2026-12-17", "2026-12-18")):
            db.execute("INSERT INTO progress_events (id, goal_id, domain, kind, text, quote, confidence, "
                       "confirmed, created_at) VALUES (?,?,?,?,?,?,?,?,?)",
                       (f"late-{n}", work, "professional", "win", "late work", "q", 1.0, 1,
                        f"{day}T23:10:00.000Z"))
        for n in range(5):
            db.execute("INSERT INTO progress_events (id, goal_id, domain, kind, text, quote, confidence, "
                       "confirmed, created_at) VALUES (?,?,?,?,?,?,?,?,?)",
                       (f"side-{n}", work, "professional", "win", "win", "q", 1.0, 1,
                        f"2026-12-{10 + n:02d}T10:00:00.000Z"))
        found = {rule for rule, *_ in progress_engine.find_conflicts(db, cfg())}
    assert {"late_work_vs_recovery", "one_sided_fortnight", "deadline_clash"} <= found
    board = stack.mem("GET", "scoreboard").json()
    assert {"late_work_vs_recovery", "one_sided_fortnight", "deadline_clash"} <= {c["rule"] for c in board["conflicts"]}
    assert any(c["evidence"].get("goal") == "Sleep better" for c in board["conflicts"]
               if c["rule"] == "late_work_vs_recovery")


def test_the_energy_baseline_is_yours_not_an_average_persons(stack):
    with stack.memory_app.state.vault.tx() as db:
        base = progress_engine.energy_baseline(db, cfg())
        assert base["wpm"] == 145 and base["from_samples"] == 0     # fixed values first
        for n in range(20):
            progress_engine.save_sample(db, f"2026-12-{10 + n % 12:02d}T10:00:00.000Z", 120 + n, 0.25, 2.0)
        base = progress_engine.energy_baseline(db, cfg())
    assert base["from_samples"] == 20 and base["wpm"] != 145


# ---------- the brain does its part (sections 10.4 and 11.2) ----------
def test_the_turn_ends_with_the_progress_noted(stack):
    stack.ollama.replies = ["Good work.",
                            '{"items": [{"kind": "win", "domain": "professional", "text": "Shipped the invoice screen",'
                            ' "goal_hint": "invoice app", "quote": "I finished the invoice app screen",'
                            ' "confidence": 0.9}]}']
    status, lines = stack.chat("Today I finished the invoice app screen.")
    assert status == 200
    assert stack.mem("GET", "scoreboard").json()["wins"]["professional"] == 1


def test_the_style_follows_the_energy_only_twice_in_a_row(stack):
    tired = {"pace_wpm": 90, "fatigue_score": 0.7, "mood_hint": "fatigued"}
    status, lines = stack.chat("How is the project going?", energy_state=tired)
    sid = lines[0]["session_id"]
    first = json.dumps(stack.ollama.prompts[-1]["messages"])
    assert "2 warm sentences" not in first                     # one reading changes nothing
    status, lines = stack.chat("And the second reading?", session_id=sid, energy_state=tired)
    second = json.dumps(stack.ollama.prompts[-1]["messages"])
    assert "2 warm sentences" in second                        # twice in a row: the style follows
    status, lines = stack.chat("Much better now.", session_id=sid,
                               energy_state={"pace_wpm": 145, "fatigue_score": 0.1, "mood_hint": "neutral"})
    third = json.dumps(stack.ollama.prompts[-1]["messages"])
    assert "2 warm sentences" in third                         # the change needs its own two readings
