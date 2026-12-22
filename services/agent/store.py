"""The agent's two neighbours: the memory's internal store and the brain's internal LLM.

Everything the agent does goes through these two doors (section 7). Nothing here reaches
the network: `common.netguard` refuses outside addresses at import time.
"""
import os

import httpx


class Store:
    """The agent's hands on the database. Only memory opens it (section 10.1)."""

    def __init__(self, base=None):
        self.base = (base or os.environ.get("MEMORY_URL", "http://memory:8000")).rstrip("/")

    def _call(self, method, path, **kw):
        with httpx.Client(timeout=30) as client:
            r = client.request(method, f"{self.base}{path}", **kw)
            r.raise_for_status()
            return r.json() if r.content else {}

    # jobs, runs, tool calls
    def job_put(self, **job):
        return self._call("POST", "/internal/v1/jobs", json=job)

    def jobs(self):
        return self._call("GET", "/internal/v1/jobs")

    def job_state(self, job_id, state, **kw):
        return self._call("POST", f"/internal/v1/jobs/{job_id}/state", json={"state": state, **kw})

    def job_attempt(self, job_id):
        return self._call("POST", f"/internal/v1/jobs/{job_id}/attempt")

    def run_start(self, job_id, goal):
        return self._call("POST", "/internal/v1/runs", json={"job_id": job_id, "goal": goal})

    def run_update(self, run_id, **fields):
        return self._call("POST", f"/internal/v1/runs/{run_id}", json=fields)

    def runs(self, limit=50):
        return self._call("GET", "/internal/v1/runs", params={"limit": limit})

    def tool_record(self, **call):
        return self._call("POST", "/internal/v1/tool_calls", json=call)

    def tool_calls(self, run_id):
        return self._call("GET", f"/internal/v1/tool_calls/{run_id}")

    def tool_undone(self, idem_key):
        return self._call("POST", "/internal/v1/tool_calls/undone", json={"idem_key": idem_key})

    # proposals, nudges, briefings, schedules
    def proposal_put(self, **proposal):
        return self._call("POST", "/internal/v1/proposals", json=proposal)

    def proposals(self, state=None):
        return self._call("GET", "/internal/v1/proposals", params={"state": state} if state else {})

    def proposal_decide(self, proposal_id, decision, by="owner"):
        return self._call("POST", f"/internal/v1/proposals/{proposal_id}/decide",
                          json={"decision": decision, "by": by})

    def nudge_put(self, **nudge):
        return self._call("POST", "/internal/v1/nudges", json=nudge)

    def nudges(self, **filters):
        return self._call("GET", "/internal/v1/nudges", params=filters)

    def nudge_state(self, nudge_id, state, **kw):
        return self._call("POST", f"/internal/v1/nudges/{nudge_id}", json={"state": state, **kw})

    def briefing_put(self, **briefing):
        return self._call("POST", "/internal/v1/briefings", json=briefing)

    def briefing(self, day=None):
        return self._call("GET", "/internal/v1/briefings", params={"day": day} if day else {})

    def schedule_put(self, **schedule):
        return self._call("POST", "/internal/v1/schedules", json=schedule)

    def schedules(self):
        return self._call("GET", "/internal/v1/schedules")

    def schedule_fired(self, schedule_id):
        return self._call("POST", f"/internal/v1/schedules/{schedule_id}/fired")

    # the graph and the truth
    def apply(self, op, **args):
        return self._call("POST", "/internal/v1/apply", json={"op": op, "args": args})

    def similar(self, text, entities=("principles",), min_similarity=0.45, limit=8):
        return self._call("POST", "/internal/v1/similar", json={"text": text, "entities": list(entities),
                                                                "min": min_similarity, "limit": limit})

    def search(self, text, types=("thought_seeds",), limit=8):
        return self._call("POST", "/internal/v1/search", json={"text": text, "types": list(types),
                                                               "limit": limit})

    def edge(self, **edge):
        return self._call("POST", "/internal/v1/edges", json=edge)

    def edge_delete(self, edge_id):
        return self._call("DELETE", f"/internal/v1/edges/{edge_id}")

    def contradiction_put(self, **row):
        return self._call("POST", "/internal/v1/contradictions", json=row)

    def contradictions(self, **filters):
        return self._call("GET", "/internal/v1/contradictions", params=filters)

    def contradiction_resolve(self, contradiction_id, state):
        return self._call("POST", f"/internal/v1/contradictions/{contradiction_id}", json={"state": state})

    def draft_put(self, **draft):
        return self._call("POST", "/internal/v1/drafts", json=draft)

    def stale(self):
        return self._call("GET", "/internal/v1/stale")

    def seeds(self):
        return self._call("GET", "/internal/v1/seeds")

    def goals(self):
        return self._call("GET", "/internal/v1/goals")

    def principles(self):
        return self._call("GET", "/internal/v1/principles")

    def progress(self, days=14):
        return self._call("GET", "/internal/v1/progress/all", params={"days": days})

    def scoreboard(self):
        return self._call("GET", "/internal/v1/scoreboard")


class Llama:
    """The brain's internal model, whatever is loaded that hour (section 8.6 stage 8).

    Structured calls name the contract class (`out`) and are checked by the brain with one
    retry; tool picking passes the allowed names. `role` chooses the day or night model.
    """

    def __init__(self, base=None):
        self.base = (base or os.environ.get("BRAIN_URL", "http://brain:8000")).rstrip("/")

    def ask(self, messages, *, out=None, tools=None, role="day", max_tokens=400, priority=2):
        body = {"messages": messages, "priority": priority, "role": role, "max_tokens": max_tokens}
        if out:
            body["out"] = out
        if tools is not None:
            body["tools"] = list(tools)
        with httpx.Client(timeout=120) as client:
            r = client.post(f"{self.base}/internal/v1/llm", json=body)
            r.raise_for_status()
            data = r.json()
        if out:
            return data.get("data", {})
        return data.get("text", "")


class Events:
    """Live events for the dashboard, through the brain's channel (section 15)."""

    def __init__(self, base=None):
        self.base = (base or os.environ.get("BRAIN_URL", "http://brain:8000")).rstrip("/")

    def emit(self, type_, payload):
        try:
            with httpx.Client(timeout=5) as client:
                client.post(f"{self.base}/internal/v1/events", json={"type": type_, "payload": payload})
        except Exception:
            pass                                  # an event that never arrives changes nothing
