"""The memory API, the Qdrant index and hybrid search, against a fake Qdrant and fake embeddings."""
import time

import httpx, pytest

from conftest import wait_for
from memory.search import content_words


def test_first_start_makes_a_key_a_recovery_code_and_a_token(locked_stack):
    r = locked_stack.http.post(f"{locked_stack.memory.url}/v1/memory/vault/unlock", json={"create": True})
    body = r.json()
    assert r.status_code == 200 and len(body["key"]) == 64 and body["recovery_code"].count("-") == 7
    assert body["token"] and locked_stack.http.get(f"{locked_stack.memory.url}/v1/memory/vault").json()["unlocked"]
    again = locked_stack.http.post(f"{locked_stack.memory.url}/v1/memory/vault/unlock", json={"create": True})
    assert again.status_code == 422 and "already exists" in again.json()["error"]["message"]


def test_the_recovery_code_opens_it_and_returns_the_key_again(locked_stack):
    created = locked_stack.http.post(f"{locked_stack.memory.url}/v1/memory/vault/unlock", json={"create": True}).json()
    r = locked_stack.http.post(f"{locked_stack.memory.url}/v1/memory/vault/lock",
                               headers={"Authorization": f"Bearer {created['token']}"})
    assert r.json() == {"unlocked": False}
    r = locked_stack.http.post(f"{locked_stack.memory.url}/v1/memory/vault/unlock",
                               json={"recovery_code": created["recovery_code"], "device_name": "phone"})
    assert r.json()["key"] == created["key"] and r.json()["token"] != created["token"]   # a new device gets its own
    bad = locked_stack.http.post(f"{locked_stack.memory.url}/v1/memory/vault/unlock", json={"key": "00" * 32})
    assert bad.status_code in (401, 422)                    # rejected either way, never opens


def test_ideas_principles_and_forgetting_through_the_api(stack):
    saved = stack.mem("POST", "ideas", {"text": "Build the invoice app with SQLite", "domain": "professional"})
    record_id = saved.json()["id"]
    assert stack.mem("GET", "ideas").json()[0]["transcript"].startswith("Build the invoice")
    assert stack.mem("PATCH", f"ideas/{record_id}", {"status": "active"}).status_code == 200
    assert stack.mem("GET", "ideas", ).json()[0]["status"] == "active"
    stack.settle()
    found = stack.mem("GET", "search?q=invoice app database").json()
    assert found["items"] and found["complete"] and found["items"][0]["id"] == record_id

    p = stack.mem("POST", "principles", {"statement": "Keep it simple."}).json()
    p2 = stack.mem("POST", "principles", {"id": p["id"], "statement": "Keep it simple, but tested."}).json()
    assert p2["version"] == 2 and stack.mem("GET", "principles").json()[0]["statement"].endswith("tested.")
    assert stack.mem("POST", "principles", {"id": p["id"], "retire": True}).status_code == 200
    assert stack.mem("GET", "principles").json() == []

    assert stack.mem("POST", "forget", {"kind": "idea", "id": record_id}).json() == {"forgotten": 1}
    assert stack.mem("GET", "ideas").json() == []
    stack.settle()
    assert stack.mem("GET", "search?q=invoice app database").json()["items"] == []
    assert all(p["payload"]["id"] != record_id for c in stack.qdrant.data.values() for p in c["points"].values())


def test_turn_returns_what_the_prompt_needs_and_saves_the_message_first(stack):
    stack.mem("POST", "ideas", {"text": "The invoice app should store everything in SQLite"})
    stack.settle()
    token = stack.http.headers["Authorization"].removeprefix("Bearer ")
    turn = stack.http.post(f"{stack.memory.url}/internal/v1/turn",
                           json={"token": token, "text": "Which database for the invoice app?", "device": "laptop",
                                 "budget": {"principles": 200, "memory": 850, "recent": 750}})
    body = turn.json()
    assert body["memory"] and body["memory"][0]["text"].startswith("The invoice app")
    assert body["message_id"] and body["session_id"] and body["complete"]
    reply = stack.http.post(f"{stack.memory.url}/internal/v1/messages",
                            json={"session_id": body["session_id"], "text": "SQLite.", "persona": "jarvis"})
    assert reply.json()["id"]
    turn2 = stack.http.post(f"{stack.memory.url}/internal/v1/turn",
                            json={"token": token, "text": "Which database for the invoice app?", "device": "laptop",
                                  "session_id": body["session_id"],
                                  "budget": {"principles": 200, "memory": 850, "recent": 750}})
    recent = turn2.json()["recent"]
    assert [m["role"] for m in recent] == ["user", "assistant"]   # the turn just asked is never its own context
    assert all(m["id"] != turn2.json()["message_id"] for m in recent)


def test_search_falls_back_to_words_when_qdrant_is_down(stack):
    stack.mem("POST", "ideas", {"text": "The invoice app runs on SQLite"})
    stack.settle()
    stack.qdrant.down = True
    found = stack.mem("GET", "search?q=invoice sqlite").json()
    assert found["items"] and found["items"][0]["text"].startswith("The invoice app") and not found["complete"]
    stack.qdrant.down = False
    assert content_words("ok thanks") == [] and content_words("What about the invoice app?") == ["invoice", "app"]


def test_the_index_repairs_itself_after_someone_deletes_qdrant(stack):
    stack.mem("POST", "ideas", {"text": "Two shops want accounts and sharing"})
    stack.settle()
    collection = stack.qdrant.data["ideas"]
    collection["points"].clear()                             # as if Qdrant were rebuilt empty
    stack.memory_app.state.index.check_all()
    stack.memory_app.state.index.wake.set()
    wait_for(lambda: not stack.memory_app.state.index.dirty)
    assert collection["points"]


def test_backup_endpoint_makes_a_checked_file(stack):
    r = stack.mem("POST", "backup")
    assert r.json()["rows"]["thought_seeds"] >= 0 and r.json()["file"].endswith(".db")
    assert stack.mem("POST", "backup").json()["file"] == r.json()["file"]   # twice a day: the second replaces the first


def test_a_wrong_token_is_refused_everywhere(stack):
    good = stack.http.headers["Authorization"].removeprefix("Bearer ")
    stack.http.headers["Authorization"] = "Bearer made-up"
    for call in (lambda: stack.mem("GET", "ideas"), lambda: stack.mem("POST", "ideas", {"text": "x"}),
                 lambda: stack.mem("POST", "forget", {"kind": "idea", "id": "x"})):
        r = call()
        assert r.status_code == 401 and r.json()["error"]["code"] == "E_AUTH"
    assert stack.http.post(f"{stack.memory.url}/internal/v1/auth", json={"token": ""}).status_code == 401
    assert stack.http.post(f"{stack.memory.url}/internal/v1/auth", json={"token": good}).json()["tier"] == "laptop"


def test_new_idea_fields_are_checked_not_echoed(stack):
    for body in ({"text": ""}, {"text": "x", "domain": "wrong"}, {"text": "x", "extra": 1}, {}):
        r = stack.mem("POST", "ideas", body)
        assert r.status_code == 422 and r.json()["error"]["code"] == "E_VALIDATION"
        assert "extra" not in r.text or "extra" in r.json()["error"]["message"]   # names, never content
    assert stack.mem("PATCH", "ideas/no-such-id", {"transcript": "x"}).json()["error"]["code"] == "E_NOT_FOUND"


def test_goals_record_what_the_interview_asks(stack):
    g = stack.mem("POST", "goals", {"title": "Ship the invoice app", "domain": "professional",
                                    "area": "work", "cadence_days": 7, "target_date": "2027-01-31"})
    assert g.status_code == 201
    stack.mem("POST", "goals", {"title": "Run three times a week", "domain": "personal", "cadence_days": 7})
    goals = stack.mem("GET", "goals").json()
    assert [x["title"] for x in goals] == ["Ship the invoice app", "Run three times a week"]
    assert stack.mem("PATCH", f"goals/{g.json()['id']}", {"status": "done"}).status_code == 200
    assert stack.mem("GET", "goals").json()[0]["status"] == "done"
    assert stack.mem("POST", "goals", {"title": "", "domain": "personal"}).status_code == 422
    assert stack.mem("PATCH", "goals/nope", {"status": "done"}).json()["error"]["code"] == "E_NOT_FOUND"


def test_an_idea_touched_on_three_days_is_marked_circular(stack):
    stack.mem("POST", "ideas", {"text": "The invoice app should grow a marketplace"})
    stack.settle()
    with stack.memory_app.state.vault.tx() as db:
        idea = db.execute("SELECT id FROM thought_seeds").fetchone()["id"]
        device = db.execute("SELECT id FROM devices LIMIT 1").fetchone()["id"]
        for n, day in enumerate(("2026-12-01", "2026-12-03", "2026-12-05")):
            db.execute("INSERT INTO ops (op_id, device_id, hlc, entity, entity_id, fields, received_at) "
                       "VALUES (?,?,?,?,?,?,?)",
                       (f"op-{n}", device, f"000000000000{n}-0000-{device}", "thought_seeds", idea, "{}",
                        f"{day}T09:00:00.000Z"))
    turn = stack.http.post(f"{stack.memory.url}/internal/v1/turn",
                           json={"token": stack.http.headers["Authorization"].removeprefix("Bearer "),
                                 "text": "What about the marketplace for the invoice app?", "device": "laptop",
                                 "budget": {"principles": 200, "memory": 850, "recent": 750}}).json()
    assert turn["circular"] == [idea]
