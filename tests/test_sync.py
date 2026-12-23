"""Sprint 5: Gravity Sync (section 13) tested with simulated devices.

The plan says simulated devices can test the sync before any phone exists, and they do:
pairing, the per-field merge in any order, clock skew, the offline queue replay with
zero data loss, the rolling cache and a live turn at home.
"""
import base64
import os
import random
import time
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from fastapi import FastAPI, Response

from fakes import Server
from sync.api import create_app as sync_app
from sync import store as store_mod


class FakeVoice:
    """The stand-in voice model: transcribe and speak, nothing more."""

    def __init__(self):
        self.app = FastAPI()

        @self.app.post("/v1/voice/transcribe")
        def transcribe():
            return {"transcript": "the accountant wants the export faster"}

        @self.app.post("/v1/voice/speak")
        def speak(body: dict):
            return Response(content=b"RIFFfake", media_type="audio/wav")


class FakeAgent:
    """The stand-in agent: it records proposal decisions."""

    def __init__(self):
        self.decisions = []
        self.app = FastAPI()

        @self.app.post("/internal/v1/proposals/{pid}/decide")
        def decide(pid: str, body: dict):
            self.decisions.append((pid, body.get("decision")))
            return {"id": pid, "state": "approved" if body.get("decision") == "approve" else "rejected"}


@pytest.fixture
def synced(stack, monkeypatch, tmp_path):
    voice, agency = FakeVoice(), FakeAgent()
    vserver, aserver = Server(voice.app), Server(agency.app)
    monkeypatch.setattr("sync.api.MEMORY", stack.memory.url)
    monkeypatch.setattr("sync.api.BRAIN", stack.brain.url)
    monkeypatch.setattr("sync.api.VOICE", vserver.url)
    monkeypatch.setattr("sync.api.AGENT", aserver.url)
    monkeypatch.setenv("JARVIS_SYNC_DB", str(tmp_path / "sync.db"))
    monkeypatch.setattr("sync.api.ADDRESS", "jarvis.lan:8444")
    app = sync_app()
    server = Server(app)
    phone = httpx.Client(timeout=20, trust_env=False)
    yield {"stack": stack, "url": server.url, "app": app, "phone": phone, "voice": voice, "agency": agency}
    phone.close()
    server.stop()
    vserver.stop()
    aserver.stop()


def owner(synced, method, path, body=None):
    return synced["stack"].http.request(method, f"{synced['url']}/v1/sync/{path}", json=body)


def pair(synced, kind="phone", name="phone"):
    p = owner(synced, "POST", "pairing", {"kind": kind}).json()
    r = synced["phone"].post(f"{synced['url']}/sync/v1/pair", json={"code": p["code"], "name": name})
    return p, r


def stamp(counter, minutes=0, device="phone-1"):
    t = datetime.now(timezone.utc) + timedelta(minutes=minutes)
    return {"time": t.strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z", "counter": counter, "device": device}


# ---- pairing (section 13.2) ----

def test_pairing_lifecycle(synced):
    p, r = pair(synced)
    assert p["address"] == "jarvis.lan:8444" and p["fingerprint"].startswith("sha256:")
    assert r.status_code == 200 and r.json()["token"]
    token = r.json()["token"]

    again = synced["phone"].post(f"{synced['url']}/sync/v1/pair", json={"code": p["code"]})
    assert again.json()["error"]["code"] == "E_PAIR"          # one code, once

    bad = synced["phone"].post(f"{synced['url']}/sync/v1/pair", json={"code": "000000"})
    assert bad.json()["error"]["code"] == "E_PAIR"

    # a code that has gone stale
    stale = owner(synced, "POST", "pairing", {"kind": "phone"}).json()
    store = synced["phone"].get(f"{synced['url']}/sync/v1/pull", headers={"Authorization": f"Bearer {token}"})
    assert store.status_code == 200                            # the token works

    # the watch pairs through the phone, both showing the same short code
    wp = owner(synced, "POST", "pairing", {"kind": "watch"}).json()
    no_phone = synced["phone"].post(f"{synced['url']}/sync/v1/pair/watch", json={"code": wp["code"]})
    assert no_phone.json()["error"]["code"] == "E_AUTH"        # only the phone may pair the watch
    w = synced["phone"].post(f"{synced['url']}/sync/v1/pair/watch", json={"code": wp["code"]},
                             headers={"Authorization": f"Bearer {token}"})
    assert w.status_code == 200 and w.json()["kind"] == "watch"

    devices = owner(synced, "GET", "devices").json()["devices"]
    assert {d["kind"] for d in devices} == {"phone", "watch"}
    removed = owner(synced, "DELETE", f"devices/{r.json()['device_id']}")
    assert removed.json()["removed"]
    dead = synced["phone"].get(f"{synced['url']}/sync/v1/pull", headers={"Authorization": f"Bearer {token}"})
    assert dead.json()["error"]["code"] == "E_AUTH"             # a lost device's token stops working


def test_expired_code(synced):
    p = owner(synced, "POST", "pairing", {"kind": "phone"}).json()
    store = synced["app"].state.store
    store.db.execute("UPDATE pairings SET expires_at='2020-01-01T00:00:00.000Z' WHERE code=?", (p["code"],))
    store.db.commit()
    r = synced["phone"].post(f"{synced['url']}/sync/v1/pair", json={"code": p["code"]})
    assert r.json()["error"]["code"] == "E_PAIR"


# ---- the merge rule (section 13.3) ----

def test_merge_newest_wins_any_order(synced):
    _, r = pair(synced)
    headers = {"Authorization": f"Bearer {r.json()['token']}"}
    idea = synced["stack"].mem("POST", "ideas", {"text": "first words"}).json()["id"]

    newer = {"id": "e2", "ref": {"type": "idea", "id": idea}, "field": "text", "value": "newest words",
             "stamp": stamp(2, minutes=-1)}
    older = {"id": "e1", "ref": {"type": "idea", "id": idea}, "field": "text", "value": "older words",
             "stamp": stamp(1, minutes=-2)}

    out = synced["phone"].post(f"{synced['url']}/sync/v1/push", json={"edits": [newer, older]}, headers=headers).json()
    assert [x["status"] for x in out["results"]] == ["accepted", "refused"]
    assert out["results"][1]["reason"] == "E_OLDER"
    assert synced["stack"].mem("GET", "ideas").json()[0]["transcript"] == "newest words"

    # sending twice is harmless
    out2 = synced["phone"].post(f"{synced['url']}/sync/v1/push", json={"edits": [newer, newer]}, headers=headers).json()
    assert [x["status"] for x in out2["results"]] == ["already", "already"]

    # the older text stays in the log
    logged = [(row["value"], row["accepted"]) for row in synced["app"].state.store.log_all()]
    assert ('"older words"', 0) in logged and ('"newest words"', 1) in logged


def test_merge_is_order_independent(synced):
    _, r = pair(synced)
    headers = {"Authorization": f"Bearer {r.json()['token']}"}
    idea = synced["stack"].mem("POST", "ideas", {"text": "base"}).json()["id"]
    edits = [{"id": f"e{i}", "ref": {"type": "idea", "id": idea}, "field": "text", "value": f"v{i}",
              "stamp": stamp(i, minutes=-30 + i)} for i in range(20)]
    for trial in range(2):                       # the same edits, shuffled twice
        random.shuffle(edits)
        synced["phone"].post(f"{synced['url']}/sync/v1/push", json={"edits": edits}, headers=headers)
    assert synced["stack"].mem("GET", "ideas").json()[0]["transcript"] == "v19"   # the newest stamp won


def test_clock_skew(synced):
    _, r = pair(synced)
    headers = {"Authorization": f"Bearer {r.json()['token']}"}
    idea = synced["stack"].mem("POST", "ideas", {"text": "base"}).json()["id"]
    future = {"id": "e9", "ref": {"type": "idea", "id": idea}, "field": "text", "value": "tomorrow",
              "stamp": stamp(9, minutes=10)}          # more than five minutes ahead
    out = synced["phone"].post(f"{synced['url']}/sync/v1/push", json={"edits": [future]}, headers=headers).json()
    assert out["results"][0]["reason"] == "E_CLOCK_SKEW"   # refused; the phone keeps it and asks you to fix the clock
    assert synced["stack"].mem("GET", "ideas").json()[0]["transcript"] == "base"


# ---- no data loss (section 13.4) ----

def test_offline_queue_replay_zero_loss(synced):
    _, r = pair(synced, kind="watch", name="watch")
    headers = {"Authorization": f"Bearer {r.json()['token']}"}
    queue = []
    for i in range(3):
        audio = f"clip-{i}".encode()
        put = synced["phone"].put(f"{synced['url']}/sync/v1/blobs/{store_mod.sha256_hex(audio)}",
                                  content=audio, headers=headers)
        assert put.json()["stored"]
        queue.append({"id": f"q{i}", "ref": {"type": "capture", "id": f"client-{i}"},
                      "field": "seed", "value": {"audio_sha": store_mod.sha256_hex(audio), "domain": "professional"},
                      "stamp": stamp(i, device="watch-1")})

    # offline nothing happened; then the queue replays — twice, because the watch cannot know
    for _ in range(2):
        out = synced["phone"].post(f"{synced['url']}/sync/v1/push", json={"edits": queue}, headers=headers).json()
    assert all(x["status"] in ("accepted", "already") for x in out["results"])
    assert sorted(out["blobs_confirmed"]) == sorted(q["value"]["audio_sha"] for q in queue)
    # the edit AND the hash are confirmed: the watch may delete its copy now, with zero loss
    texts = [i["transcript"] for i in synced["stack"].mem("GET", "ideas").json()]
    assert texts.count("the accountant wants the export faster") == 3


def test_capture_without_transcript_is_pending(synced, monkeypatch):
    monkeypatch.setattr("sync.api.VOICE", "http://127.0.0.1:1")      # the voice service is down
    _, r = pair(synced, kind="watch", name="watch")
    headers = {"Authorization": f"Bearer {r.json()['token']}"}
    audio = b"quiet-clip"
    synced["phone"].put(f"{synced['url']}/sync/v1/blobs/{store_mod.sha256_hex(audio)}", content=audio, headers=headers)
    out = synced["phone"].post(f"{synced['url']}/sync/v1/push", json={"edits": [
        {"id": "q0", "ref": {"type": "capture", "id": "c0"}, "field": "seed",
         "value": {"audio_sha": store_mod.sha256_hex(audio)}, "stamp": stamp(0, device="watch-1")}]},
        headers=headers).json()
    assert out["results"][0]["status"] == "accepted"
    assert out["blobs_confirmed"] == [store_mod.sha256_hex(audio)]
    assert synced["stack"].mem("GET", "ideas").json()[0]["transcript"] == "[voice seed, transcription pending]"


# ---- the rolling cache (section 13.4) ----

def test_rolling_cache_is_a_slice(synced):
    _, r = pair(synced)
    headers = {"Authorization": f"Bearer {r.json()['token']}"}
    stack = synced["stack"]
    stack.mem("POST", "ideas", {"text": "recent idea"})
    stack.mem("POST", "goals", {"title": "keep this goal", "domain": "professional", "cadence_days": 7})
    stack.mem("POST", "goals", {"title": "dropped goal", "domain": "professional", "cadence_days": 7})
    goals = stack.mem("GET", "goals").json()
    dropped = [g for g in goals if g["title"] == "dropped goal"][0]
    stack.mem("PATCH", f"goals/{dropped['id']}", {"status": "dropped"})
    stack.mem("POST", "principles", {"statement": "a principle that must never reach the phone cache",
                                     "kind": "principle", "domain": "professional"})
    client = synced["app"].state.client
    client.post(f"{stack.memory.url}/internal/v1/proposals", json={
        "action": "archive", "target_type": "thought_seeds", "target_id": "x", "patch": {}, "reason": "old"})
    client.post(f"{stack.memory.url}/internal/v1/briefings", json={
        "day": "2026-12-22", "text": "the morning whisper", "source_ids": [], "quality": "full"})
    client.post(f"{stack.memory.url}/internal/v1/drafts", json={
        "kind": "checklist", "title": "debate pack", "body": "Why now?\nWhat would you cut?"})

    cache = synced["phone"].get(f"{synced['url']}/sync/v1/cache", headers=headers).json()
    assert any(i.get("transcript") == "recent idea" or i.get("text") == "recent idea" for i in cache["ideas"])
    assert [g["title"] for g in cache["active_goals"]] == ["keep this goal"]
    assert len(cache["open_proposals"]) == 1
    assert cache["latest_briefing"]["text"] == "the morning whisper"
    assert cache["debate_packs"][0]["body"].startswith("Why now?")
    joined = str(cache)
    assert "a principle that must never reach the phone cache" not in joined   # never the full memory
    assert "dropped goal" not in joined


# ---- a live turn and a decision at home (sections 14.2 and 15) ----

def test_turn_and_proposal_decide(synced):
    _, r = pair(synced)
    headers = {"Authorization": f"Bearer {r.json()['token']}"}
    synced["stack"].ollama.replies.append("Keep it short.")       # the model's answer
    turn = synced["phone"].post(f"{synced['url']}/sync/v1/turn", json={"text": "How should I phrase this?"},
                                headers=headers)
    out = turn.json()
    assert out["text"] == "Keep it short."
    assert base64.b64decode(out["audio"]).startswith(b"RIFF")     # text and audio, section 14.2

    d = synced["phone"].post(f"{synced['url']}/sync/v1/proposals/p1/decide", json={"decision": "approve"},
                             headers=headers)
    assert d.json()["state"] == "approved"
    assert synced["agency"].decisions == [("p1", "approve")]


def test_pull_converges_devices(synced):
    _, a = pair(synced, name="phone")
    wp = owner(synced, "POST", "pairing", {"kind": "watch"}).json()
    b = synced["phone"].post(f"{synced['url']}/sync/v1/pair/watch", json={"code": wp["code"]},
                             headers={"Authorization": f"Bearer {a.json()['token']}"})
    ha, hb = {"Authorization": f"Bearer {a.json()['token']}"}, {"Authorization": f"Bearer {b.json()['token']}"}
    idea = synced["stack"].mem("POST", "ideas", {"text": "base"}).json()["id"]
    edit = {"id": "e1", "ref": {"type": "idea", "id": idea}, "field": "text", "value": "from the watch",
            "stamp": stamp(1, device="watch-1")}
    synced["phone"].post(f"{synced['url']}/sync/v1/push", json={"edits": [edit]}, headers=hb)
    pulled = synced["phone"].get(f"{synced['url']}/sync/v1/pull?since=0", headers=ha).json()
    assert [e["value"] for e in pulled["edits"]] == ["from the watch"]   # the phone converges


# ---- the exit gate of Sprint 5: three devices offline, zero loss ----

def test_exit_gate_three_devices_offline(synced):
    """Watch records offline; the phone and the laptop converge on reconnection."""
    _, ph = pair(synced, name="phone")
    phone_headers = {"Authorization": f"Bearer {ph.json()['token']}"}
    wp = owner(synced, "POST", "pairing", {"kind": "watch"}).json()
    w = synced["phone"].post(f"{synced['url']}/sync/v1/pair/watch", json={"code": wp["code"]},
                             headers=phone_headers)
    watch_headers = {"Authorization": f"Bearer {w.json()['token']}"}

    # airplane mode on the watch: two seeds queue locally, nothing reaches anyone
    queued = []
    for i in range(2):
        audio = f"w{i}".encode()
        sha = store_mod.sha256_hex(audio)
        queued.append({"id": f"wq{i}", "ref": {"type": "capture", "id": f"c{i}"},
                       "field": "seed", "value": {"audio_sha": sha, "text": f"seed {i} from the wrist"},
                       "stamp": stamp(i, device="watch-1")})

    # home again: the queue replays to the laptop, and the phone pulls the same edits
    for i, item in enumerate(queued):
        audio = f"w{i}".encode()
        assert store_mod.sha256_hex(audio) == item["value"]["audio_sha"]
        synced["phone"].put(f"{synced['url']}/sync/v1/blobs/{item['value']['audio_sha']}",
                            content=audio, headers=watch_headers)
    out = synced["phone"].post(f"{synced['url']}/sync/v1/push", json={"edits": queued}, headers=watch_headers).json()
    assert all(x["status"] == "accepted" for x in out["results"])          # zero data loss
    assert sorted(out["blobs_confirmed"]) == sorted(q["value"]["audio_sha"] for q in queued)

    laptop = synced["stack"].mem("GET", "ideas").json()
    assert sorted(i["transcript"] for i in laptop) == ["seed 0 from the wrist", "seed 1 from the wrist"]
    pulled = synced["phone"].get(f"{synced['url']}/sync/v1/pull?since=0", headers=phone_headers).json()
    assert len(pulled["edits"]) == 2                                       # the phone converges too
    cache = synced["phone"].get(f"{synced['url']}/sync/v1/cache", headers=phone_headers).json()
    assert len(cache["ideas"]) == 2                                         # and its rolling cache is seamless
