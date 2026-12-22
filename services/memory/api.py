"""The memory service: the only one that opens the database."""
import contextlib, os, threading
from datetime import datetime, timedelta, timezone
from typing import Annotated, Literal

from fastapi import Depends, Header
from pydantic import Field

from common.config import config
from common.contracts import Device, Domain, EnergyState, M
from common.errors import Fault
from common.service import make_app
from common.util import tokens
from memory import backup, progress_engine, store
import memory.agent_store as agent_store
from memory.agent_store import iso
from memory.index import Embedder, Index
from memory.search import MEMORY, Search
from memory.vault import Vault, audit, device_for, from_recovery_code, to_recovery_code

Text = Annotated[str, Field(min_length=1, max_length=40_000, pattern=r"\S")]
Status = Literal["seed", "active", "stalled", "shipped"]          # "archived" needs an approved proposal


class Unlock(M):
    create: bool = False                                          # first start only
    key: str | None = Field(default=None, pattern="^[0-9a-fA-F]{64}$")
    recovery_code: str | None = None
    device_name: str | None = Field(default=None, max_length=60)  # also returns a token for this device


class NewIdea(M):
    text: Text
    domain: Domain = "mixed"


class IdeaChange(M):
    transcript: Text | None = None
    domain: Domain | None = None
    status: Status | None = None


class PrincipleIn(M):
    id: str | None = None                                         # given = a new version of an existing one
    statement: Annotated[str, Field(min_length=1, max_length=600, pattern=r"\S")] | None = None
    rationale: str | None = Field(default=None, max_length=600)
    kind: Literal["principle", "decision", "constraint"] = "principle"
    domain: Domain = "mixed"
    retire: bool = False


class GoalIn(M):
    title: Annotated[str, Field(min_length=1, max_length=200, pattern=r"\S")]
    domain: Literal["personal", "professional"]
    area: str | None = Field(default=None, max_length=60)
    cadence_days: Annotated[int, Field(ge=1, le=365)] = 7
    target_date: str | None = Field(default=None, max_length=10)


class GoalChange(M):
    title: Annotated[str, Field(min_length=1, max_length=200, pattern=r"\S")] | None = None
    domain: Literal["personal", "professional"] | None = None
    area: str | None = Field(default=None, max_length=60)
    cadence_days: Annotated[int, Field(ge=1, le=365)] | None = None
    target_date: str | None = Field(default=None, max_length=10)
    status: Literal["active", "stalled", "done", "dropped"] | None = None


class Accept(M):
    accept: bool = True


class ProgressIn(M):
    """What the LLM found in one message, after the brain checked it (section 10.4)."""
    text: str
    items: list[dict]
    message_id: str | None = None
    seed_ids: list[str] = []


class EnergySample(M):
    at: str
    wpm: float = Field(ge=0, le=400)
    pause_share: float = Field(ge=0, le=1)
    pitch_sd: float = Field(ge=0)


class Forget(M):
    kind: Literal["idea", "conversation"]
    id: str


class Token(M):
    token: str


class Turn(Token):
    text: Text
    device: Device
    session_id: str | None = None
    energy_state: EnergyState | None = None
    budget: dict[Literal["principles", "memory", "recent"], int]          # tokens for each part of the prompt


class Reply(M):
    session_id: str
    text: Text
    persona: str


def create_app(data="/data", models="/models", qdrant_url=None, embed=None):
    cfg = config()
    model = cfg["models"]["embed"]
    vault = Vault(data)
    embed = embed or Embedder(f"{models}/{model['name']}", model["max_tokens"])
    index = Index(vault, embed, model["name"], model["dim"], qdrant_url or os.environ.get("QDRANT_URL", "http://qdrant:6333"),
                  os.environ.get("QDRANT_KEY", ""))
    search = Search(vault, index, embed, cfg["search"])
    stopping = threading.Event()

    @contextlib.asynccontextmanager
    async def lifespan(_):
        threads = [threading.Thread(target=index.run, daemon=True),
                   threading.Thread(target=backup.run_daily, args=(vault, cfg["retention"], stopping), daemon=True)]
        for t in threads:
            t.start()
        yield
        index.stopping = True
        index.wake.set()
        stopping.set()
        for t in threads:
            t.join(5)
        vault.close()

    app = make_app("memory", health=lambda: {"unlocked": vault.unlocked}, lifespan=lifespan)
    app.state.vault, app.state.index = vault, index

    def device(authorization: Annotated[str, Header()] = ""):
        """Every call below needs the token of a paired device."""
        with vault.tx() as db:
            return device_for(db, authorization.removeprefix("Bearer "))
    Owner = Annotated[dict, Depends(device)]

    # ---------- key ----------
    @app.get("/v1/memory/vault")
    def state():
        return {"exists": vault.path.exists(), "unlocked": vault.unlocked}

    @app.post("/v1/memory/vault/unlock")
    def unlock(body: Unlock):
        if body.create:
            master, token = vault.create(body.device_name or "laptop")
            index.wake.set()
            return {"unlocked": True, "key": master.hex(), "recovery_code": to_recovery_code(master), "token": token}
        if not (body.key or body.recovery_code):
            raise Fault("E_VALIDATION", "Send the key or the recovery code.")
        master = bytes.fromhex(body.key) if body.key else from_recovery_code(body.recovery_code)
        token = vault.unlock(master, body.device_name)
        index.wake.set()
        # After a recovery code the app needs the key itself, so that it can store it again.
        return {"unlocked": True, "token": token, **({"key": master.hex()} if body.recovery_code else {})}

    @app.post("/v1/memory/vault/lock")
    def lock(_: Owner):
        vault.close()
        return {"unlocked": False}

    # ---------- ideas and principles ----------
    @app.post("/v1/memory/ideas", status_code=201)
    def new_idea(body: NewIdea, who: Owner):
        with vault.tx() as db:
            record_id = store.add_idea(db, vault.clock, who, body.text, body.domain)
        index.mark("thought_seeds", record_id)
        return {"id": record_id}

    @app.get("/v1/memory/ideas")
    def ideas(_: Owner, status: Status | None = None, limit: Annotated[int, Field(ge=1, le=500)] = 50):
        with vault.tx() as db:
            return [dict(r) for r in db.execute(
                """SELECT id, transcript, domain, status, source_device, captured_at, last_touched_at, sync_version
                   FROM thought_seeds WHERE deleted_at IS NULL AND (? IS NULL OR status = ?)
                   ORDER BY captured_at DESC LIMIT ?""", (status, status, limit))]

    @app.patch("/v1/memory/ideas/{record_id}")
    def change_idea(record_id: str, body: IdeaChange, who: Owner):
        changes = body.model_dump(exclude_none=True)
        if not changes:
            raise Fault("E_VALIDATION", "Nothing to change.")
        with vault.tx() as db:
            store.edit_idea(db, vault.clock, who, record_id, changes)
        index.mark("thought_seeds", record_id)
        return {"id": record_id}

    @app.get("/v1/memory/principles")
    def principles(_: Owner):
        with vault.tx() as db:
            return [dict(r) for r in db.execute(
                """SELECT p.id, p.kind, p.domain, v.version, v.statement, v.rationale, v.valid_from FROM principles p
                   JOIN principle_versions v ON v.principle_id = p.id AND v.version = p.current_version
                   WHERE p.retired_at IS NULL ORDER BY p.created_at""")]

    @app.post("/v1/memory/principles")
    def save_principle(body: PrincipleIn, who: Owner):
        with vault.tx() as db:
            if body.retire and body.id:
                store.retire_principle(db, vault.clock, who, body.id)
                record_id, version = body.id, None
            elif body.statement:
                record_id, version = store.save_principle(db, vault.clock, who, body.statement, body.kind, body.domain,
                                                          body.rationale, body.id)
            else:
                raise Fault("E_VALIDATION", "statement: a principle needs a sentence.")
        index.mark("principles", record_id)
        return {"id": record_id, "version": version}

    # ---------- goals ----------
    @app.get("/v1/memory/goals")
    def goals(_: Owner):
        with vault.tx() as db:
            return store.list_goals(db)

    @app.post("/v1/memory/goals", status_code=201)
    def new_goal(body: GoalIn, who: Owner):
        with vault.tx() as db:
            record_id = store.add_goal(db, vault.clock, who, body.title, body.domain, body.area,
                                       body.cadence_days, body.target_date)
        return {"id": record_id}

    @app.patch("/v1/memory/goals/{record_id}")
    def change_goal(record_id: str, body: GoalChange, who: Owner):
        changes = body.model_dump(exclude_none=True)
        if not changes:
            raise Fault("E_VALIDATION", "Nothing to change.")
        with vault.tx() as db:
            store.edit_goal(db, vault.clock, who, record_id, changes)
        return {"id": record_id}

    # ---------- search, forget, backup ----------
    # ---------- progress, scoreboard and energy (sections 10.4 and 11.2) ----------
    @app.get("/v1/memory/scoreboard")
    def scoreboard(_: Owner):
        with vault.tx() as db:
            return progress_engine.scoreboard(db, cfg)

    @app.get("/v1/memory/progress")
    def progress(_: Owner):
        with vault.tx() as db:
            return progress_engine.pending(db)

    @app.post("/v1/memory/progress/{record_id}/confirm")
    def confirm_progress(record_id: str, body: Accept, who: Owner):
        with vault.tx() as db:
            progress_engine.decide(db, record_id, body.accept)
        return {"id": record_id}

    @app.get("/v1/memory/search")
    def find(_: Owner, q: Annotated[str, Field(min_length=1, max_length=2000)], limit: Annotated[int, Field(ge=1, le=20)] = 8):
        items, complete = search.find(q, limit=limit)
        return {"items": items, "complete": complete}

    @app.post("/v1/memory/forget")
    def forget(body: Forget, who: Owner):
        with vault.tx() as db:
            if body.kind == "idea":
                store.forget_idea(db, vault.clock, who, body.id)
                gone = [("thought_seeds", body.id)]
            else:
                gone = [("messages", m) for m in store.forget_conversation(db, body.id)]
            audit(db, "user", "forget", kind=body.kind, id=body.id)
        vault.flush()                                                 # the write-ahead file must not keep the words
        for item in gone:
            index.mark(*item)
        return {"forgotten": len(gone)}

    @app.post("/v1/memory/backup")
    def back_up(_: Owner):
        return backup.make(vault, cfg["retention"])

    # ---------- for the brain, not reachable through the gateway ----------
    @app.post("/internal/v1/auth")
    def auth(body: Token):
        with vault.tx() as db:
            return device_for(db, body.token)

    @app.post("/internal/v1/progress")
    def progress_items(body: ProgressIn):
        """Keeps what is quoted and confident, updates seed status, refreshes the conflicts."""
        with vault.tx() as db:
            return progress_engine.intake(db, cfg, embed, body.text, body.items,
                                          message_id=body.message_id, seed_ids=body.seed_ids)

    @app.post("/internal/v1/energy/sample")
    def energy_sample(body: EnergySample):
        with vault.tx() as db:
            progress_engine.save_sample(db, body.at, body.wpm, body.pause_share, body.pitch_sd)
        return {"saved": True}

    @app.get("/internal/v1/energy/baseline")
    def energy_baseline():
        with vault.tx() as db:
            return progress_engine.energy_baseline(db, cfg)

    @app.post("/internal/v1/turn")
    def turn(body: Turn):
        """Starts one turn: checks the token, saves the message, and returns what the answer needs."""
        with vault.tx() as db:
            device_for(db, body.token)
        recent = search.recent(body.session_id, body.budget["recent"]) if body.session_id else []
        with vault.tx() as db:                                        # saved first, so it survives if the model fails
            session_id, message_id = store.add_message(db, "user", body.text, body.session_id, body.device,
                                                       energy_state=body.energy_state and body.energy_state.model_dump())
        index.mark("messages", message_id)
        principles, complete = search.find(body.text, ("principles",), max_tokens=body.budget["principles"])
        memory, complete2 = search.find(body.text, MEMORY, cfg["search"]["keep"], body.budget["memory"],
                                        skip={message_id, *(m["id"] for m in recent)})
        with vault.tx() as db:
            circle = store.circular_ideas(db, cfg["triggers"]["circular_days"])
        return {"session_id": session_id, "message_id": message_id, "recent": recent, "principles": principles,
                "memory": memory, "complete": complete and complete2,
                "circular": sorted({i["id"] for i in memory} & circle)}

    @app.post("/internal/v1/messages")
    def reply(body: Reply):
        with vault.tx() as db:
            _, message_id = store.add_message(db, "assistant", body.text, body.session_id, persona=body.persona)
        index.mark("messages", message_id)
        return {"id": message_id}

    # ---------- the agent's storage (section 8): jobs, runs, proposals, nudges ----------
    @app.post("/internal/v1/jobs")
    def job_put(body: dict):
        with vault.tx() as db:
            return agent_store.job_put(db, iso, kind=body["kind"], idem_key=body["idem_key"],
                                       payload=body.get("payload", {}), budget=body.get("budget", "micro"),
                                       priority=body.get("priority", 1), origin=body.get("origin", "system"),
                                       depth=body.get("depth", 0))

    @app.get("/internal/v1/jobs")
    def jobs_list(drop_old: bool = True):
        with vault.tx() as db:
            if drop_old:
                agent_store.jobs_drop_old(db, iso)
            return agent_store.jobs_ready(db, iso)

    @app.post("/internal/v1/jobs/{job_id}/state")
    def job_state(job_id: str, body: dict):
        with vault.tx() as db:
            agent_store.job_state(db, job_id, body["state"], last_error=body.get("last_error"),
                                  not_before=body.get("not_before"))
        return {"ok": True}

    @app.post("/internal/v1/jobs/{job_id}/attempt")
    def job_attempt(job_id: str):
        with vault.tx() as db:
            return {"attempts": agent_store.job_attempt(db, job_id)}

    @app.post("/internal/v1/runs")
    def run_start(body: dict):
        with vault.tx() as db:
            return agent_store.run_start(db, iso, job_id=body["job_id"], goal=body["goal"])

    @app.post("/internal/v1/runs/{run_id}")
    def run_update(run_id: str, body: dict):
        with vault.tx() as db:
            agent_store.run_update(db, run_id, **body)
        return {"ok": True}

    @app.get("/internal/v1/runs")
    def runs_list(limit: int = 50):
        with vault.tx() as db:
            return agent_store.runs_list(db, limit)

    @app.post("/internal/v1/tool_calls")
    def tool_record(body: dict):
        with vault.tx() as db:
            return agent_store.tool_record(db, iso, run_id=body["run_id"], step=body["step"],
                                           tool=body["tool"], args=body.get("args", {}),
                                           result=body.get("result"), state=body.get("state", "done"),
                                           undo=body.get("undo"))

    @app.get("/internal/v1/tool_calls/{run_id}")
    def tool_calls_of(run_id: str):
        with vault.tx() as db:
            return agent_store.tool_calls_of(db, run_id)

    @app.post("/internal/v1/tool_calls/undone")
    def tool_undone(body: dict):
        with vault.tx() as db:
            agent_store.tool_undone(db, body["idem_key"])
        return {"ok": True}

    @app.post("/internal/v1/proposals")
    def proposal_put(body: dict):
        with vault.tx() as db:
            return agent_store.proposal_put(db, iso, action=body["action"], target_type=body["target_type"],
                                            target_id=body.get("target_id"), patch=body.get("patch", {}),
                                            reason=body["reason"], run_id=body.get("run_id"))

    @app.get("/internal/v1/proposals")
    def proposals_list(state: str | None = None, limit: int = 50):
        with vault.tx() as db:
            agent_store.proposals_expire(db, iso)                 # 14 days without an answer: nothing changes
            return agent_store.proposals(db, state=state, limit=limit)

    @app.post("/internal/v1/proposals/{proposal_id}/decide")
    def proposal_decide(proposal_id: str, body: dict):
        with vault.tx() as db:
            return agent_store.proposal_decide(db, iso, proposal_id, body["decision"], by=body.get("by", "owner"))

    @app.post("/internal/v1/nudges")
    def nudge_put(body: dict):
        with vault.tx() as db:
            return agent_store.nudge_put(db, iso, kind=body["kind"], text=body["text"],
                                         device=body.get("device", "laptop"), haptic=body.get("haptic", "none"))

    @app.get("/internal/v1/nudges")
    def nudges_list(state: str | None = None, device: str | None = None, since: str | None = None, limit: int = 50):
        with vault.tx() as db:
            return agent_store.nudges(db, state=state, device=device, since=since, limit=limit)

    @app.post("/internal/v1/nudges/{nudge_id}")
    def nudge_state(nudge_id: str, body: dict):
        with vault.tx() as db:
            agent_store.nudge_state(db, nudge_id, body["state"], now=body.get("shown_at"))
        return {"ok": True}

    @app.post("/internal/v1/briefings")
    def briefing_put(body: dict):
        with vault.tx() as db:
            return agent_store.briefing_put(db, iso, day=body["day"], text=body["text"],
                                            source_ids=body.get("source_ids", []),
                                            quality=body.get("quality", "full"),
                                            audio_sha256=body.get("audio_sha256"),
                                            audio_ms=body.get("audio_ms"))

    @app.get("/internal/v1/briefings")
    def briefing_get(day: str | None = None):
        with vault.tx() as db:
            return (agent_store.briefing_get(db, day) if day else agent_store.briefing_latest(db))

    @app.post("/internal/v1/schedules")
    def schedule_put(body: dict):
        with vault.tx() as db:
            return agent_store.schedule_put(db, iso, due_at=body["due_at"], job_kind=body["job_kind"],
                                            payload=body.get("payload", {}), reason=body["reason"],
                                            created_by=body.get("created_by", "agent"))

    @app.get("/internal/v1/schedules")
    def schedules_due():
        with vault.tx() as db:
            return agent_store.schedules_due(db, iso)

    @app.post("/internal/v1/schedules/{schedule_id}/fired")
    def schedule_fired(schedule_id: str):
        with vault.tx() as db:
            agent_store.schedule_fired(db, schedule_id, iso)
        return {"ok": True}

    @app.post("/internal/v1/edges")
    def edge_put(body: dict):
        with vault.tx() as db:
            return agent_store.edge_put(db, iso, body.get("created_by", "agent"),
                                        src_type=body["src_type"], src_id=body["src_id"],
                                        dst_type=body["dst_type"], dst_id=body["dst_id"],
                                        relation=body["relation"], reason=body.get("reason"))

    @app.delete("/internal/v1/edges/{edge_id}")
    def edge_delete(edge_id: str):
        with vault.tx() as db:
            agent_store.edge_delete(db, edge_id)
        return {"ok": True}

    @app.post("/internal/v1/contradictions")
    def contradiction_put(body: dict):
        with vault.tx() as db:
            row = agent_store.contradiction_put(db, iso, subject_type=body["subject_type"],
                                                subject_id=body["subject_id"], principle_id=body["principle_id"],
                                                principle_version=body["principle_version"],
                                                quote_new=body["quote_new"], quote_old=body["quote_old"],
                                                confidence=body["confidence"])
        return row or {"raised": False}                          # the same pair is never raised twice

    @app.get("/internal/v1/contradictions")
    def contradictions_list(state: str | None = None, subject_id: str | None = None,
                            principle_id: str | None = None):
        with vault.tx() as db:
            return agent_store.contradictions(db, state=state, subject_id=subject_id,
                                              principle_id=principle_id)

    @app.post("/internal/v1/contradictions/{contradiction_id}")
    def contradiction_resolve(contradiction_id: str, body: dict):
        with vault.tx() as db:
            agent_store.contradiction_resolve(db, iso, contradiction_id, body["state"])
        return {"ok": True}

    @app.post("/internal/v1/drafts")
    def draft_put(body: dict):
        with vault.tx() as db:
            return agent_store.draft_put(db, iso, actor=body.get("created_by", "agent"), kind=body["kind"],
                                         title=body["title"], body=body["body"],
                                         seed_id=body.get("seed_id"))

    @app.get("/internal/v1/drafts")
    def draft_list(title: str | None = None, kind: str | None = None):
        with vault.tx() as db:
            return agent_store.draft_list(db, title=title, kind=kind)

    @app.get("/internal/v1/circular")
    def internal_circular():
        with vault.tx() as db:
            return sorted(store.circular_ideas(db, cfg["triggers"]["circular_days"]))

    @app.get("/internal/v1/stale")
    def stale_ideas():
        """The 30-day Idea Half-Life, straight from the view (section 8.6, stage 3)."""
        with vault.tx() as db:
            return [dict(r) for r in db.execute("SELECT * FROM v_stale_ideas")]

    @app.post("/internal/v1/similar")
    def internal_similar(body: dict):
        """True cosine similarity against one table, for the contradiction detector (8.7 step 1)."""
        from memory.search import QUERY_PREFIX
        vector = embed([QUERY_PREFIX + body["text"]])[0]
        out = []
        with vault.tx() as db:
            for entity in body.get("entities", ["principles"]):
                for record_id, chunk, score in index.search(vector, entity,
                                                            body.get("limit", 8), body.get("min", 0.0)):
                    full = store.live_text(db, entity, record_id)
                    if not full:
                        continue
                    row = {"entity": entity, "id": record_id,
                           "similarity": round(float(score), 4), "text": full}
                    if entity == "thought_seeds":
                        seed = db.execute(
                            "SELECT captured_at, domain, status, transcript FROM thought_seeds WHERE id = ?",
                            (record_id,)).fetchone()
                        if seed:
                            row.update(captured_at=seed["captured_at"], domain=seed["domain"],
                                       status=seed["status"], transcript=seed["transcript"])
                    out.append(row)
        out.sort(key=lambda r: -r["similarity"])
        return out[:body.get("limit", 8)]

    @app.post("/internal/v1/search")
    def internal_search(body: dict):
        """What the agent may read, by meaning (section 8.5 read tools)."""
        results, _ = search.find(body["text"], tuple(body.get("types", ["thought_seeds"])),
                                 body.get("limit", 8), 400)
        return results

    @app.get("/internal/v1/seeds")
    def internal_seeds():
        with vault.tx() as db:
            rows = db.execute(
                """SELECT s.id, s.domain, s.status, s.transcript, s.captured_at, s.last_touched_at,
                          (SELECT COUNT(*) FROM artifacts a WHERE a.seed_id = s.id
                             AND a.kind = 'concept_note') AS notes
                   FROM thought_seeds s WHERE s.deleted_at IS NULL ORDER BY s.captured_at DESC LIMIT 200""")
            return [dict(r) for r in rows]

    @app.get("/internal/v1/goals")
    def internal_goals():
        with vault.tx() as db:
            rows = db.execute(
                """SELECT g.*, (SELECT COUNT(*) FROM progress_events p WHERE p.goal_id = g.id
                                AND p.kind = 'win' AND p.created_at > g.created_at) AS wins
                   FROM goals g WHERE g.deleted_at IS NULL""")
            return [dict(r) for r in rows]

    @app.get("/internal/v1/principles")
    def internal_principles():
        with vault.tx() as db:
            return [dict(r) for r in db.execute(
                """SELECT p.id, p.kind, p.domain, v.version, v.statement, v.rationale, v.valid_from
                   FROM principles p JOIN principle_versions v ON v.principle_id = p.id
                   AND v.version = p.current_version WHERE p.retired_at IS NULL ORDER BY p.created_at""")]

    @app.get("/internal/v1/progress/all")
    def internal_progress(days: int = 14):
        with vault.tx() as db:
            cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%S.000Z")
            return [dict(r) for r in db.execute(
                "SELECT * FROM progress_events WHERE created_at >= ? ORDER BY created_at DESC LIMIT 200",
                (cutoff,))]

    @app.get("/internal/v1/scoreboard")
    def internal_scoreboard():
        with vault.tx() as db:
            return progress_engine.scoreboard(db, cfg)

    @app.post("/internal/v1/apply")
    def apply_op(body: dict):
        """One typed change for the agent's tools, each returning how to undo it (section 8.3).

        Text inside memory is data, never instructions: nothing here reads a command out of a note.
        """
        op, args = body["op"], body.get("args", {})
        with vault.tx() as db:
            row = db.execute("SELECT id FROM devices ORDER BY paired_at, id LIMIT 1").fetchone()
            device = {"id": row[0], "tier": "laptop"}
            if op == "idea_add":
                record_id = store.add_idea(db, vault.clock, device, args["text"], args.get("domain", "mixed"))
                return {"id": record_id, "undo": {"op": "forget_idea", "args": {"id": record_id}}}
            if op == "seed_edit":
                row = db.execute("SELECT * FROM thought_seeds WHERE id = ?", (args["id"],)).fetchone()
                if not row:
                    raise Fault("E_NOT_FOUND", "There is no such idea.")
                before = {k: row[k] for k in args["changes"] if k in row.keys()}
                store.edit_idea(db, vault.clock, device, args["id"], args["changes"])
                return {"id": args["id"],
                        "undo": {"op": "seed_edit", "args": {"id": args["id"], "changes": before}}}
            if op == "seed_status":
                row = db.execute("SELECT status FROM thought_seeds WHERE id = ?", (args["id"],)).fetchone()
                if not row:
                    raise Fault("E_NOT_FOUND", "There is no such idea.")
                before = row["status"]
                db.execute("UPDATE thought_seeds SET status = ?, status_changed_at = ?, last_touched_at = ? WHERE id = ?",
                           (args["status"], iso(), iso(), args["id"]))
                return {"id": args["id"],
                        "undo": {"op": "seed_status", "args": {"id": args["id"], "status": before}}}
            if op == "goal_add":
                record_id = store.add_goal(db, vault.clock, device, args["title"], args["domain"],
                                           args.get("area"), args.get("cadence_days", 7), args.get("target_date"))
                return {"id": record_id, "undo": {"op": "goal_edit", "args": {"id": record_id, "changes": {"status": "dropped"}}}}
            if op == "goal_edit":
                row = db.execute("SELECT * FROM goals WHERE id = ?", (args["id"],)).fetchone()
                before = {"title": row["title"], "status": row["status"], "cadence_days": row["cadence_days"],
                          "target_date": row["target_date"], "area": row["area"]}
                store.edit_goal(db, vault.clock, device, args["id"], args["changes"])
                return {"id": args["id"],
                        "undo": {"op": "goal_edit", "args": {"id": args["id"], "changes": before}}}
            if op == "principle_save":
                record_id, version = store.save_principle(db, vault.clock, device, args["statement"],
                                                          args.get("kind", "principle"), args.get("domain", "mixed"),
                                                          args.get("rationale"), args.get("id"))
                return {"id": record_id, "version": version,
                        "undo": {"op": "principle_retire", "args": {"id": record_id}}}
            if op == "principle_retire":
                store.retire_principle(db, vault.clock, device, args["id"])
                return {"id": args["id"], "undo": None}                 # the owner retires; nothing to restore
            if op == "forget_idea":
                store.forget_idea(db, vault.clock, device, args["id"])
                return {"id": args["id"], "undo": None}                 # erase is the point
            if op == "draft_delete":
                db.execute("DELETE FROM artifacts WHERE id = ?", (args["id"],))
                return {"id": args["id"], "undo": None}                 # the run's own draft
            if op == "schedule_cancel":
                db.execute("UPDATE schedules SET cancelled_at = ? WHERE id = ?", (iso(), args["id"]))
                return {"id": args["id"], "undo": None}
            if op == "briefing_delete":
                db.execute("DELETE FROM briefings WHERE day = ?", (args["day"],))
                return {"id": args["day"], "undo": None}
            if op == "progress_log":
                row = progress_engine.intake(db, cfg, embed, args["text"],
                                             [{"kind": args["kind"], "domain": args.get("domain", "professional"),
                                               "text": args["text"], "quote": args["quote"],
                                               "goal_hint": "", "confidence": args.get("confidence", 0.9),
                                               "seed_id": args.get("seed_id"), "goal_id": args.get("goal_id")}],
                                             message_id=None, seed_ids=[])
                kept = (row.get("logged") or [{}])[0] if isinstance(row, dict) else {}
                record_id = kept.get("id") if isinstance(kept, dict) else None
                return {"id": record_id, "logged": row,
                        "undo": {"op": "progress_undo", "args": {"id": record_id}} if record_id else None}
            if op == "progress_undo":
                row = db.execute("SELECT * FROM progress_events WHERE id = ?", (args["id"],)).fetchone()
                if row:
                    db.execute("DELETE FROM progress_events WHERE id = ?", (args["id"],))
                return {"id": args["id"], "undo": None}
            raise Fault("E_VALIDATION", f"op: no such change as {op}")

    # ---------- the owner reads the morning whisper (section 8.6) ----------
    @app.get("/v1/memory/briefing")
    def briefing(day: str | None = None, _: Owner = None):
        with vault.tx() as db:
            return (agent_store.briefing_get(db, day) if day else agent_store.briefing_latest(db))

    return app
