"""The memory service: the only one that opens the database."""
import contextlib, os, threading
from typing import Annotated, Literal

from fastapi import Depends, Header
from pydantic import Field

from common.config import config
from common.contracts import Device, Domain, EnergyState, M
from common.errors import Fault
from common.service import make_app
from common.util import tokens
from memory import backup, progress_engine, store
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

    return app
