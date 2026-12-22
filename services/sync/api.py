"""The sync service: pairing and phone sync on the home network (sections 13 and 15).

The phone always calls the laptop over TLS (the gateway terminates it on port 8444 and
offers only this API). Nothing here talks to the internet, and the laptop stores only a
hash of each device token. While the memory is locked every call answers E_LOCKED and
the phone keeps its queue.
"""
import base64
import os

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response

from sync.store import Store, now_iso

MEMORY = os.environ.get("MEMORY_URL", "http://memory:8000")
BRAIN = os.environ.get("BRAIN_URL", "http://brain:8000")
VOICE = os.environ.get("VOICE_URL", "http://voice:8000")
AGENT = os.environ.get("AGENT_URL", "http://agent:8000")
ADDRESS = os.environ.get("SYNC_ADDRESS", "jarvis.lan:8444")
FINGERPRINT = os.environ.get("SYNC_FINGERPRINT", "sha256:" + "0" * 43)
MAX_BLOB = 20 * 1024 * 1024

# Which memory operation writes which replicated field (sections 8.5 and 13.3).
OP_FOR = {
    ("idea", "text"): ("seed_edit", lambda ref, v: {"id": ref, "changes": {"transcript": v}}),
    ("idea", "domain"): ("seed_edit", lambda ref, v: {"id": ref, "changes": {"domain": v}}),
    ("idea", "status"): ("seed_status", lambda ref, v: {"id": ref, "status": v}),
    ("goal", "text"): ("goal_edit", lambda ref, v: {"id": ref, "changes": {"title": v}}),
    ("goal", "status"): ("goal_edit", lambda ref, v: {"id": ref, "changes": {"status": v}}),
    ("principle", "statement"): ("principle_save", lambda ref, v: {"id": ref, "statement": v, "kind": "principle", "domain": "mixed"}),
}


def _err(code, message, status=400, retry=False):
    return JSONResponse({"error": {"code": code, "message": message, "retry": retry}}, status_code=status)


def create_app():
    app = FastAPI()
    store = Store(os.environ.get("JARVIS_SYNC_DB", "/data/sync/sync.db"))
    client = httpx.Client(timeout=30)
    app.state.store, app.state.client = store, client

    # ---- helpers ----

    def owner_ok(request: Request):
        token = (request.headers.get("authorization") or "").replace("Bearer ", "")
        if not token:
            return False
        try:
            r = client.post(f"{MEMORY}/internal/v1/auth", json={"token": token})
            return r.status_code == 200 and bool(r.json())
        except httpx.HTTPError:
            return False

    def device_ok(request: Request):
        token = (request.headers.get("authorization") or "").replace("Bearer ", "")
        return store.device_for(token)

    def event(kind, payload):
        try:
            client.post(f"{BRAIN}/internal/v1/events", json={"type": kind, "payload": payload})
        except httpx.HTTPError:
            pass

    def memory_apply(op, args):
        r = client.post(f"{MEMORY}/internal/v1/apply", json={"op": op, "args": args})
        if r.status_code == 423:
            raise Locked()
        r.raise_for_status()
        return r.json()

    class Locked(Exception):
        pass

    def apply_edit(edit):
        """Write one accepted edit into memory (or create a captured idea)."""
        ref_type, field = edit["ref"]["type"], edit["field"]
        value = edit.get("value")
        if ref_type == "capture":
            text = (value or {}).get("text")
            audio_sha = (value or {}).get("audio_sha")
            if not text and audio_sha:
                data = store.blob_get(audio_sha)
                if data is not None:
                    try:
                        tr = client.post(f"{VOICE}/v1/voice/transcribe", content=data,
                                         headers={"Content-Type": "application/octet-stream"})
                        text = (tr.json().get("transcript") if tr.status_code == 200 else None)
                    except httpx.HTTPError:
                        text = None
            out = memory_apply("idea_add", {"text": text or "[voice seed, transcription pending]",
                                           "domain": (value or {}).get("domain", "mixed")})
            store.map_ref(edit["ref"]["id"], out["id"])
            return out
        key = (ref_type, field)
        if key not in OP_FOR:
            raise ValueError(f"no rule for {ref_type}.{field}")
        op, make = OP_FOR[key]
        return memory_apply(op, make(store.resolve_ref(edit["ref"]["id"]), value))

    # ---- owner side: the dashboard (section 13.2) ----

    @app.post("/v1/sync/pairing")
    def pairing_new(request: Request, body: dict):
        if not owner_ok(request):
            return _err("E_AUTH", "the owner's key is required", 401)
        kind = body.get("kind", "phone")
        p = store.pairing_create(kind)
        return {**p, "address": ADDRESS, "fingerprint": FINGERPRINT}

    @app.get("/v1/sync/pairing")
    def pairing_list(request: Request):
        if not owner_ok(request):
            return _err("E_AUTH", "the owner's key is required", 401)
        return {"pairings": store.pairing_list(), "address": ADDRESS, "fingerprint": FINGERPRINT}

    @app.get("/v1/sync/devices")
    def devices_list(request: Request):
        if not owner_ok(request):
            return _err("E_AUTH", "the owner's key is required", 401)
        return {"devices": store.devices()}

    @app.delete("/v1/sync/devices/{device_id}")
    def device_remove(request: Request, device_id: str):
        if not owner_ok(request):
            return _err("E_AUTH", "the owner's key is required", 401)
        store.device_remove(device_id)          # a lost device's token stops working
        event("sync.status", {"device": device_id, "state": "removed"})
        return {"removed": device_id}

    # ---- phone and watch side: https://<laptop>:8444 (section 15) ----

    @app.post("/sync/v1/pair")
    def pair(body: dict):
        pairing = store.pairing_use(str(body.get("code", "")))
        if not pairing:
            return _err("E_PAIR", "the code is unknown, used or expired", 400)
        out = store.device_add(pairing["kind"], body.get("name") or pairing["kind"])
        event("sync.status", {"device": out["device_id"], "state": "paired"})
        return {"token": out["token"], "device_id": out["device_id"], "kind": pairing["kind"]}

    @app.post("/sync/v1/pair/watch")
    def pair_watch(request: Request, body: dict):
        phone = device_ok(request)
        if not phone or phone["kind"] != "phone":
            return _err("E_AUTH", "the phone pairs the watch", 401)
        pairing = store.pairing_use(str(body.get("code", "")))
        if not pairing or pairing["kind"] != "watch":
            return _err("E_PAIR", "the code is unknown, used or expired", 400)
        out = store.device_add("watch", body.get("name") or "watch")   # both screens show this code
        event("sync.status", {"device": out["device_id"], "state": "paired", "via": phone["id"]})
        return {"token": out["token"], "device_id": out["device_id"], "kind": "watch"}

    @app.post("/sync/v1/push")
    def push(request: Request, body: dict):
        device = device_ok(request)
        if not device:
            return _err("E_AUTH", "unknown or removed device", 401)
        results, blobs_confirmed = [], []
        try:
            for edit in body.get("edits", []):
                status, reason = store.merge(edit, apply_edit)
                results.append({"id": edit.get("id"), "status": status, **({"reason": reason} if reason else {})})
                value = edit.get("value")
                audio_sha = value.get("audio_sha") if isinstance(value, dict) else None
                if audio_sha and store.blob_has(audio_sha):
                    blobs_confirmed.append(audio_sha)   # both the edit and the hash: safe to delete
        except Locked:
            return _err("E_LOCKED", "the memory is locked; keep the queue and try again", 423, retry=True)
        rev = store.log_since(0)["rev"]
        event("sync.status", {"device": device["id"], "state": "pushed", "count": len(results)})
        return {"rev": rev, "results": results, "blobs_confirmed": blobs_confirmed}

    @app.get("/sync/v1/pull")
    def pull(request: Request, since: int = 0, limit: int = 500):
        device = device_ok(request)
        if not device:
            return _err("E_AUTH", "unknown or removed device", 401)
        return store.log_since(since, min(limit, 500))

    @app.put("/sync/v1/blobs/{sha256}")
    async def blob_put(request: Request, sha256: str):
        device = device_ok(request)
        if not device:
            return _err("E_AUTH", "unknown or removed device", 401)
        data = await request.body()
        if len(data) > MAX_BLOB:
            return _err("E_TOO_BIG", "blobs are at most 20 MB", 413)
        got = store.blob_put(data)
        if got != sha256:
            return _err("E_HASH", "the bytes do not match the name", 400)
        return {"stored": got, "len": len(data)}

    @app.get("/sync/v1/blobs/{sha256}")
    def blob_get(request: Request, sha256: str):
        device = device_ok(request)
        if not device:
            return _err("E_AUTH", "unknown or removed device", 401)
        data = store.blob_get(sha256)
        if data is None:
            return _err("E_MISSING", "no such blob", 404)
        return Response(content=data, media_type="application/octet-stream")

    @app.get("/sync/v1/cache")
    def cache(request: Request):
        """The rolling cache of section 13.4: a slice of memory, never the whole thing."""
        device = device_ok(request)
        if not device:
            return _err("E_AUTH", "unknown or removed device", 401)
        try:
            seeds = client.get(f"{MEMORY}/internal/v1/seeds").json()
            goals = client.get(f"{MEMORY}/internal/v1/goals").json()
            proposals = client.get(f"{MEMORY}/internal/v1/proposals").json()
            briefings = client.get(f"{MEMORY}/internal/v1/briefings").json()
            drafts = client.get(f"{MEMORY}/internal/v1/drafts").json()
        except httpx.HTTPError as exc:
            body = getattr(getattr(exc, "response", None), "json", lambda: {})()
            code = (body.get("error", {}) or {}).get("code", "E_LOCKED") if isinstance(body, dict) else "E_LOCKED"
            return _err(code, "the memory is not answering; keep the cache", 423 if code == "E_LOCKED" else 502, retry=True)
        week = now_iso()[:10]
        items = seeds if isinstance(seeds, list) else seeds.get("seeds", [])
        recent = [s for s in items if str(s.get("captured_at", "")) >= week[:-2] + "01"] or items[-20:]
        active = [g for g in (goals if isinstance(goals, list) else goals.get("goals", []))
                  if g.get("status", "active") == "active"]
        open_props = [p for p in (proposals if isinstance(proposals, list) else proposals.get("proposals", []))
                      if p.get("state", "open") in ("open", "pending")]
        bl = briefings if isinstance(briefings, list) else ([briefings] if briefings else [])
        packs = [d for d in (drafts if isinstance(drafts, list) else drafts.get("drafts", []))
                 if d.get("title") == "debate pack"]      # the dream's stage 6 wrote these
        return {"rev": store.log_since(0)["rev"], "ideas": recent, "active_goals": active,
                "open_proposals": open_props, "latest_briefing": (bl[-1] if bl else None),
                "debate_packs": packs}

    @app.post("/sync/v1/turn")
    def turn(request: Request, body: dict):
        """One live conversation turn at home (section 14.2): text and, if the voice
        service answers, audio too."""
        device = device_ok(request)
        if not device:
            return _err("E_AUTH", "unknown or removed device", 401)
        text = str(body.get("text", ""))[:2000]
        try:
            r = client.post(f"{BRAIN}/internal/v1/llm", json={
                "messages": [{"role": "user", "content":
                              "You are JARVIS, a terse private assistant on the owner's phone. "
                              "Answer in one or two sentences.\n\n" + text}],
                "role": "day", "priority": 2, "max_tokens": 220})
            if r.status_code != 200:
                return _err("E_LOCKED", "the model is not answering; keep the queue", 423, retry=True)
            answer = (r.json().get("text") or "").strip() or "Say that again?"
        except httpx.HTTPError:
            return _err("E_LOCKED", "the model is not answering; keep the queue", 423, retry=True)
        audio = None
        try:
            sp = client.post(f"{VOICE}/v1/voice/speak", json={"text": answer})
            if sp.status_code == 200 and sp.headers.get("content-type", "").startswith("audio"):
                audio = base64.b64encode(sp.content).decode()
        except httpx.HTTPError:
            pass
        return {"text": answer, **({"audio": audio} if audio else {})}

    @app.post("/sync/v1/proposals/{proposal_id}/decide")
    def proposal_decide(request: Request, proposal_id: str, body: dict):
        device = device_ok(request)
        if not device:
            return _err("E_AUTH", "unknown or removed device", 401)
        try:
            r = client.post(f"{AGENT}/internal/v1/proposals/{proposal_id}/decide",
                            json={"decision": body.get("decision")})
            return JSONResponse(r.json(), status_code=r.status_code)
        except httpx.HTTPError:
            return _err("E_DOWN", "the agent is not answering", 502, retry=True)

    return app
