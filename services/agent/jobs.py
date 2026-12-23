"""Triggers, the job runner, the host guard and undo (sections 8.2, 8.4, 8.5).

Each trigger creates at most one job (the idempotent key), child jobs never create more
jobs (`depth <= 1` in the schema), and background work waits two minutes after the owner's
last message. The pause switch is a file: it survives restarts until it is turned on again.
"""
import json
import os
import time
from datetime import datetime, timedelta, timezone

from agent.graph import BUDGETS, Runner

RETRY_1, RETRY_2 = 30, 300                        # seconds (section 8.4)
HOST_GUARD_WAIT = 15 * 60
NIGHT = (1, 6)


def _now():
    return datetime.now(timezone.utc)


def iso(dt=None, hours=0):
    dt = dt or _now()
    return (dt + timedelta(hours=hours)).strftime("%Y-%m-%dT%H:%M:%S.000Z")


class Agent:
    def __init__(self, store, llm, events, *, data_dir="/data/agent"):
        self.store, self.llm, self.events = store, llm, events
        self.data_dir = data_dir
        self.heartbeat = None                     # from the desktop app, forwarded by the brain

    # ---------- the pause switch (section 8.1): stays off after a restart ----------
    @property
    def paused(self):
        return os.path.exists(os.path.join(self.data_dir, "paused"))

    def pause(self):
        os.makedirs(self.data_dir, exist_ok=True)
        open(os.path.join(self.data_dir, "paused"), "w").close()

    def resume(self):
        try:
            os.remove(os.path.join(self.data_dir, "paused"))
        except FileNotFoundError:
            pass

    # ---------- the host guard (section 8.4) ----------
    def host_report(self, payload):
        self.heartbeat = dict(payload, at=iso())

    def host_is_safe(self, now=None):
        h = self.heartbeat
        if not h:
            return False
        try:
            beat = datetime.fromisoformat(h["at"].replace("Z", "+00:00"))
        except Exception:
            return False
        if (now or _now()) - beat > timedelta(seconds=30):
            return False
        if not h.get("on_ac"):
            return False
        gpu = h.get("gpu_temp_c")
        if gpu is not None and gpu >= 83:
            return False
        if gpu is not None and h.get("_cooling") and gpu >= 75:
            return False
        used = h.get("gpu_used_mb")
        if used is not None and used > 1500:
            return False
        return True

    def busy_with_owner(self):
        """Background jobs wait until 2 minutes after the owner's last message (8.2)."""
        h = self.heartbeat or {}
        last = h.get("last_message_at")
        if not last:
            return False
        try:
            return (_now() - datetime.fromisoformat(last.replace("Z", "+00:00"))) < timedelta(minutes=2)
        except Exception:
            return False

    # ---------- triggers (section 8.2) ----------
    def tick(self, now=None):
        now = now or _now()
        if self.paused:
            return []
        queued = []
        seeds = self.store.seeds() or []
        goals = self.store.goals() or []
        today = now.strftime("%Y-%m-%d")

        # new voice seed: always enrich (transcript, title, domain, concept note)
        for idea in seeds:
            if int(idea.get("notes") or 0) == 0 and idea.get("transcript"):
                queued.append(self._queue("enrich_seed", f"enrich_seed:{idea['id']}",
                                          {"seed_id": idea["id"]}, "micro", depth=1))

        # a burst of ideas: 3 or more seeds in 2 hours, then 10 quiet minutes
        cutoff2h = (now - timedelta(hours=2)).strftime("%Y-%m-%dT%H:%M:%S.000Z")
        cutoff10m = (now - timedelta(minutes=10)).strftime("%Y-%m-%dT%H:%M:%S.000Z")
        recent = [s for s in seeds if (s.get("captured_at") or "") >= cutoff2h]
        if len(recent) >= 3 and not any((s.get("captured_at") or "") >= cutoff10m for s in seeds):
            queued.append(self._queue("micro_synthesis", f"micro_synthesis:{today}", {}, "micro", depth=1))

        # new idea or decision: the contradiction check
        for idea in recent:
            queued.append(self._queue("check_contradiction", f"check_contradiction:{idea['id']}",
                                      {"seed_id": idea["id"]}, "micro", depth=1))

        # stalled goal: no win for twice the goal's normal rhythm
        for goal in goals:
            if goal.get("status") != "active":
                continue
            cadence = int(goal.get("cadence_days") or 7)
            last_win = goal.get("last_win") or goal.get("created_at") or iso()
            try:
                silent = (now - datetime.fromisoformat(last_win.replace("Z", "+00:00"))).days
            except Exception:
                silent = 0
            if silent >= 2 * cadence:
                week = now.strftime("%G-W%V")
                queued.append(self._queue("nudge_goal", f"nudge_goal:{goal['id']}:{week}",
                                          {"goal_id": goal["id"], "title": goal.get("title")}, "micro", depth=1))

        # going in circles: the same idea on 3 days and still not started
        for seed_id in self._circular():
            queued.append(self._queue("deadpool_review", f"deadpool_review:{seed_id}",
                                      {"seed_id": seed_id}, "micro", depth=1))

        # a check-in is due
        for row in self.store.schedules():
            queued.append(self._queue(row["job_kind"], f"schedule:{row['id']}", row, "micro", depth=1))
            self.store.schedule_fired(row["id"])

        # night: 01:00 to 06:00, plugged in, idle 15 minutes, last run at least 20 hours ago
        h = self.heartbeat or {}
        idle = int(h.get("idle_seconds") or 0)
        hour = now.hour
        from agent.dream_cycle import already_ran
        dream_key = f"dream:{today}"
        if NIGHT[0] <= hour < NIGHT[1] and h.get("on_ac") and idle >= 15 * 60:
            queued.append(self._queue("dream_cycle", dream_key, {"day": today}, "dream_total", depth=1))
        elif h.get("on_ac") and idle >= 60 * 60 and not already_ran(self.data_dir):
            queued.append(self._queue("dream_cycle", dream_key, {"day": today}, "dream_total", depth=1))
        return [q for q in queued if q]

    def _circular(self):
        try:
            return self.store._call("GET", "/internal/v1/circular")
        except Exception:
            return []

    def _queue(self, kind, key, payload, budget, depth=0):
        return self.store.job_put(kind=kind, idem_key=key, payload=payload, budget=budget,
                                  priority=1 if depth == 0 else 0, origin="trigger", depth=depth)

    # ---------- the runner ----------
    def run_next(self, budget_override=None):
        if self.paused:
            return None
        jobs = self.store.jobs()
        if not jobs:
            return None
        job = jobs[0]
        if job.get("origin") != "owner" and self.busy_with_owner():
            return {"job_id": job["id"], "state": "waiting"}        # two minutes after the last message
        if job["kind"] == "dream_cycle":
            return {"job_id": job["id"], **self.run_dream(job)}
        attempts = self.store.job_attempt(job["id"])
        runner = Runner(self.store, self.llm, self.events,
                        host_is_safe=self.host_is_safe, source=job.get("source", ""))
        result = runner.run(goal=self._goal_of(job), budget=budget_override or job.get("budget", "micro"),
                            background=job.get("depth", 0) > 0 or job["kind"] != "chat_task",
                            thread_id=job["id"])
        reason = result.get("stop_reason") or ""
        if reason == "HOST_GUARD":
            self.store.job_state(job["id"], "queued", not_before=iso(hours=HOST_GUARD_WAIT / 3600))
        elif reason.startswith("ERROR") and attempts < 3:
            wait = RETRY_1 if attempts == 1 else RETRY_2
            self.store.job_state(job["id"], "queued", not_before=iso() if False else _iso_in(wait),
                                 last_error=reason)
        elif reason.startswith("ERROR"):
            self.store.job_state(job["id"], "failed", last_error=reason)   # the third failure is final
        else:
            self.store.job_state(job["id"], "done")
        return {"job_id": job["id"], "state": reason, **result}

    def run_dream(self, job):
        from agent.dream_cycle import dream
        if self.paused or not self.host_is_safe():
            self.store.job_state(job["id"], "queued", not_before=iso(hours=0.25))
            return {"state": "HOST_GUARD"}
        report = dream(self.store, self.llm, self.events, data_dir=self.data_dir, speak=self._speak)
        self.store.job_state(job["id"], "done")
        self.events.emit("job.update", {"job_id": job["id"], "dream": report})
        return {"state": "done", "report": report}

    def _speak(self, text):
        """Time the whisper against the real voice service (section 8.6 stage 7)."""
        import httpx
        base = os.environ.get("VOICE_URL", "http://voice:8000")
        with httpx.Client(timeout=60) as client:
            r = client.post(f"{base}/internal/v1/speak", json={"text": text})
            r.raise_for_status()
            return r.json()

    def _goal_of(self, job):
        payload = job.get("payload") or {}
        if isinstance(payload, str):
            payload = json.loads(payload)
        return payload.get("goal") or payload.get("text") or payload.get("reason") or job["kind"]

    # ---------- undo (section 8.5: every write records how to reverse it) ----------
    def undo_run(self, run_id):
        calls = self.store.tool_calls(run_id)
        reversed_ = 0
        for call in calls:                       # newest first
            if call.get("state") != "done" or not call.get("undo"):
                continue
            undo = call["undo"]
            try:
                if "undo_apply" in undo and undo["undo_apply"]:
                    self.store.apply(undo["undo_apply"]["op"], **undo["undo_apply"]["args"])
                elif "undo_edge" in undo:
                    self.store.edge_delete(undo["undo_edge"])
                elif "undo_draft" in undo:
                    self.store.apply("draft_delete", id=undo["undo_draft"])
                elif "undo_nudge" in undo:
                    self.store.nudge_state(undo["undo_nudge"], "suppressed")
                elif "undo_schedule" in undo:
                    self.store.apply("schedule_cancel", id=undo["undo_schedule"])
                elif "undo_briefing" in undo:
                    day, before = undo["undo_briefing"]["day"], undo["undo_briefing"].get("before")
                    if before:
                        self.store.briefing_put(**{k: before[k] for k in
                                                   ("day", "text", "source_ids", "quality", "audio_ms")
                                                   if k in before})
                    else:
                        self.store.apply("briefing_delete", day=day)
                else:
                    continue
                self.store.tool_undone(call["idem_key"])
                reversed_ += 1
            except Exception:
                continue
        self.events.emit("job.update", {"run_id": run_id, "undone": reversed_})
        return {"run_id": run_id, "undone": reversed_}


def _iso_in(seconds):
    return (_now() + timedelta(seconds=seconds)).strftime("%Y-%m-%dT%H:%M:%S.000Z")
