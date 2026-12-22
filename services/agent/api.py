"""The agent's own endpoints (section 17.1): proposals, runs with undo, jobs and the pause switch."""
import os

from pydantic import BaseModel, Field

from common.errors import Fault
from common.service import make_app
from agent.jobs import Agent
from agent.store import Events, Llama, Store


class Decide(BaseModel):
    decision: str = Field(pattern="^(approve|reject)$")
    by: str = "owner"
    note: str | None = None


class JobIn(BaseModel):
    kind: str = "user_goal"
    goal: str | None = None
    text: str | None = None
    budget: str = "dream_stage"


class CheckIn(BaseModel):
    text: str
    subject_type: str = "message"
    subject_id: str | None = None


class DecideContradiction(BaseModel):
    choice: str = Field(pattern="^(keep|update|exception|dismiss)$")
    principle_id: str | None = None
    statement: str | None = None


def create_app(store=None, llm=None, events=None, data_dir=None):
    store = store or Store()
    llm = llm or Llama()
    events = events or Events()
    agent = Agent(store, llm, events, data_dir=data_dir or os.environ.get("DATA_DIR", "/data/agent"))

    app = make_app("agent", health=lambda: {"paused": agent.paused})

    # ---------- the owner ----------
    @app.get("/v1/agent/proposals")
    def proposals(state: str | None = "pending"):
        return store.proposals(state)

    @app.post("/v1/agent/proposals/{proposal_id}/decide")
    def decide(proposal_id: str, body: Decide):
        row = store.proposal_decide(proposal_id, body.decision, by=body.by)
        if not row:
            raise Fault("E_NOT_FOUND", "proposal: no such proposal.")
        if body.decision == "approve":
            from agent.approve import execute
            result = execute(store, row)
            events.emit("proposal.voted", {"id": proposal_id, "decision": body.decision, "result": result})
            return {"proposal": row, "executed": result}
        events.emit("proposal.voted", {"id": proposal_id, "decision": body.decision})
        return {"proposal": row}

    @app.get("/v1/agent/runs")
    def runs(limit: int = 50):
        out = []
        for run in store.runs(limit):
            run["tool_calls"] = store.tool_calls(run["id"])
            out.append(run)
        return out

    @app.post("/v1/agent/runs/{run_id}/undo")
    def undo(run_id: str):
        return agent.undo_run(run_id)

    @app.post("/v1/agent/jobs")
    def start_job(body: JobIn):
        if agent.paused:
            raise Fault("E_BUSY", "Background work is paused.")
        job = store.job_put(kind=body.kind, idem_key=f"owner:{body.kind}:{(body.goal or body.text or '')[:40]}",
                            payload={"goal": body.goal, "text": body.text}, budget=body.budget,
                            priority=2, origin="owner", depth=0)
        events.emit("job.update", {"job_id": job["id"], "state": "queued"})
        return job

    @app.post("/v1/agent/pause")
    def pause():
        agent.pause()
        events.emit("job.update", {"paused": True})
        return {"paused": True}

    @app.post("/v1/agent/resume")
    def resume():
        agent.resume()
        events.emit("job.update", {"paused": False})
        return {"paused": False}

    @app.get("/v1/agent/status")
    def status():
        return {"paused": agent.paused, "host": agent.heartbeat}

    # ---------- the brain and the desktop app ----------
    @app.post("/internal/v1/host")
    def host(payload: dict):
        agent.host_report(payload)
        return {"ok": True}

    @app.post("/internal/v1/tick")
    def tick():
        queued = agent.tick()
        ran = agent.run_next()
        return {"queued": len(queued), "ran": ran}

    @app.post("/internal/v1/dream")
    def dream_now():
        from agent.dream_cycle import dream
        if agent.paused:
            raise Fault("E_BUSY", "Background work is paused.")
        report = dream(store, llm, events, data_dir=agent.data_dir, speak=agent._speak)
        return report

    @app.post("/internal/v1/check")
    def check(body: CheckIn):
        """The brain asks before answering: does this idea contradict a principle? (8.7)"""
        from agent import contradiction
        return {"pushback": contradiction.check(store, llm, events, body.text,
                                                subject_type=body.subject_type,
                                                subject_id=body.subject_id)}

    @app.post("/internal/v1/proposals/{proposal_id}/decide")
    def decide_internal(proposal_id: str, body: Decide):
        return decide(proposal_id, body)        # the phone may decide through the sync service

    @app.post("/internal/v1/contradictions/{contradiction_id}/decide")
    def decide_contradiction(contradiction_id: str, body: DecideContradiction):
        from agent import contradiction
        return contradiction.decide(store, contradiction_id, body.choice,
                                    principle_id=body.principle_id, statement=body.statement)

    @app.get("/internal/v1/agent/state")
    def agent_state():
        return {"paused": agent.paused}

    return app
