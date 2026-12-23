"""Storage for the agent: jobs, runs, tool calls, proposals, nudges, briefings and schedules.

Only `memory` opens the database (section 10.1), so the agent asks for every row through the
internal API and this module writes them. Jobs have idempotent keys (section 8.2), tool calls
carry their own undo (section 8.3), and anything the agent may not do alone lives in `proposals`.
"""
import json
import uuid
from datetime import datetime, timedelta, timezone


def _id():
    return uuid.uuid4().hex


def iso(days=0, hours=0):
    """A UTC stamp like every other row in the database."""
    return (datetime.now(timezone.utc) + timedelta(days=days, hours=hours)).strftime("%Y-%m-%dT%H:%M:%S.000Z")


# ---------- jobs (section 8.2) ----------
def job_put(db, now, *, kind, idem_key, payload, budget="micro", priority=1, origin="system", depth=0):
    """One job per key: the same trigger never queues twice."""
    row = db.execute("SELECT * FROM jobs WHERE idem_key = ?", (idem_key,)).fetchone()
    if row:
        return dict(row)
    job = {"id": _id(), "kind": kind, "idem_key": idem_key, "priority": priority, "budget": budget,
           "payload": json.dumps(payload, sort_keys=True), "origin": origin, "depth": depth,
           "state": "queued", "attempts": 0, "not_before": None, "lease_until": None,
           "last_error": None, "created_at": now()}
    db.execute(
        """INSERT INTO jobs (id, kind, idem_key, priority, budget, payload, origin, depth, state,
                             attempts, not_before, lease_until, last_error, created_at)
           VALUES (:id, :kind, :idem_key, :priority, :budget, :payload, :origin, :depth, :state,
                   :attempts, :not_before, :lease_until, :last_error, :created_at)""", job)
    return job


def jobs_ready(db, now, *, limit=10):
    at = now()
    return [dict(r) for r in db.execute(
        """SELECT * FROM jobs WHERE state = 'queued' AND (not_before IS NULL OR not_before <= ?)
           ORDER BY priority DESC, created_at LIMIT ?""", (at, limit))]


def job_state(db, job_id, state, *, last_error=None, not_before=None):
    db.execute("UPDATE jobs SET state = ?, last_error = COALESCE(?, last_error), not_before = ? WHERE id = ?",
               (state, last_error, not_before, job_id))


def job_attempt(db, job_id):
    db.execute("UPDATE jobs SET attempts = attempts + 1, state = 'running' WHERE id = ?", (job_id,))
    return db.execute("SELECT attempts FROM jobs WHERE id = ?", (job_id,)).fetchone()["attempts"]


def jobs_drop_old(db, now, *, hours=24):
    """A job older than a day is dropped; the next dream cycle picks up anything it missed."""
    cutoff = iso(hours=-hours)
    cur = db.execute("UPDATE jobs SET state = 'dead' WHERE state IN ('queued','paused') AND created_at < ?",
                     (cutoff,))
    return cur.rowcount


def jobs_waiting(db):
    return [dict(r) for r in db.execute("SELECT * FROM jobs WHERE state = 'queued'")]


# ---------- runs and tool calls (section 8.3) ----------
def run_start(db, now, *, job_id, goal):
    run = {"id": _id(), "job_id": job_id, "goal": goal, "steps": 0, "tokens": 0,
           "stop_reason": None, "started_at": now(), "ended_at": None}
    db.execute("""INSERT INTO runs (id, job_id, goal, steps, tokens, stop_reason, started_at, ended_at)
                  VALUES (:id, :job_id, :goal, :steps, :tokens, :stop_reason, :started_at, :ended_at)""", run)
    return run


def run_update(db, run_id, *, steps=None, tokens=None, stop_reason=None, ended_at=None):
    run = dict(db.execute("SELECT * FROM runs WHERE id = ?", (run_id,)).fetchone())
    db.execute("UPDATE runs SET steps = ?, tokens = ?, stop_reason = ?, ended_at = ? WHERE id = ?",
               (run["steps"] if steps is None else steps,
                run["tokens"] if tokens is None else tokens,
                run["stop_reason"] if stop_reason is None else stop_reason,
                run["ended_at"] if ended_at is None else ended_at, run_id))


def runs_list(db, limit=50):
    return [dict(r) for r in db.execute(
        "SELECT * FROM runs ORDER BY started_at DESC LIMIT ?", (limit,))]


def tool_record(db, now, *, run_id, step, tool, args, result=None, state="done", undo=None):
    """idem_key = run:step:tool, so a replayed step never writes twice."""
    key = f"{run_id}:{step}:{tool}"
    row = db.execute("SELECT * FROM tool_calls WHERE idem_key = ?", (key,)).fetchone()
    if row:
        return dict(row)
    call = {"idem_key": key, "run_id": run_id, "step": step, "tool": tool,
            "args": json.dumps(args, sort_keys=True), "result": json.dumps(result) if result is not None else None,
            "state": state, "undo": json.dumps(undo, sort_keys=True) if undo else None, "at": now()}
    db.execute("""INSERT INTO tool_calls (idem_key, run_id, step, tool, args, result, state, undo, at)
                  VALUES (:idem_key, :run_id, :step, :tool, :args, :result, :state, :undo, :at)""", call)
    return call


def tool_calls_of(db, run_id):
    rows = [dict(r) for r in db.execute(
        "SELECT * FROM tool_calls WHERE run_id = ? ORDER BY at DESC, step DESC", (run_id,))]
    for r in rows:
        r["args"] = json.loads(r["args"])
        r["undo"] = json.loads(r["undo"]) if r["undo"] else None
        r["result"] = json.loads(r["result"]) if r["result"] else None
    return rows


def tool_undone(db, idem_key):
    db.execute("UPDATE tool_calls SET state = 'undone' WHERE idem_key = ?", (idem_key,))


# ---------- proposals (section 8.1) ----------
def proposal_put(db, now, *, action, target_type, target_id, patch, reason, run_id=None):
    """Anything the agent may not do alone waits here for 14 days and then expires."""
    proposal = {"id": _id(), "run_id": run_id, "action": action, "target_type": target_type,
                "target_id": target_id, "patch": json.dumps(patch, sort_keys=True), "reason": reason,
                "state": "pending", "created_at": now(), "expires_at": iso(days=14),
                "decided_at": None, "decided_on": None}
    db.execute(
        """INSERT INTO proposals (id, run_id, action, target_type, target_id, patch, reason, state,
                                  created_at, expires_at, decided_at, decided_on)
           VALUES (:id, :run_id, :action, :target_type, :target_id, :patch, :reason, :state,
                   :created_at, :expires_at, :decided_at, :decided_on)""", proposal)
    proposal["patch"] = json.loads(proposal["patch"])
    return proposal


def proposals(db, *, state=None, limit=50):
    if state:
        rows = db.execute("SELECT * FROM proposals WHERE state = ? ORDER BY created_at DESC LIMIT ?",
                          (state, limit))
    else:
        rows = db.execute("SELECT * FROM proposals ORDER BY created_at DESC LIMIT ?", (limit,))
    out = []
    for r in rows:
        r = dict(r)
        r["patch"] = json.loads(r["patch"])
        out.append(r)
    return out


def proposal_get(db, proposal_id):
    r = db.execute("SELECT * FROM proposals WHERE id = ?", (proposal_id,)).fetchone()
    if not r:
        return None
    r = dict(r)
    r["patch"] = json.loads(r["patch"])
    return r


def proposal_decide(db, now, proposal_id, decision, *, by):
    r = proposal_get(db, proposal_id)
    if not r or r["state"] != "pending":
        return r
    db.execute("UPDATE proposals SET state = ?, decided_at = ?, decided_on = ? WHERE id = ?",
               (decision, now(), by, proposal_id))
    return proposal_get(db, proposal_id)


def proposals_expire(db, now):
    cur = db.execute(
        "UPDATE proposals SET state = 'expired' WHERE state = 'pending' AND expires_at < ?", (now(),))
    return cur.rowcount


# ---------- nudges (section 8.8) ----------
def nudge_put(db, now, *, kind, text, device, haptic="none"):
    nudge = {"id": _id(), "kind": kind, "text": text, "device": device, "haptic": haptic,
             "state": "queued", "created_at": now(), "shown_at": None}
    db.execute("""INSERT INTO nudges (id, kind, text, device, haptic, state, created_at, shown_at)
                  VALUES (:id, :kind, :text, :device, :haptic, :state, :created_at, :shown_at)""", nudge)
    return nudge


def nudges(db, *, state=None, device=None, since=None, limit=50):
    sql, args = "SELECT * FROM nudges WHERE 1=1", []
    if state:
        sql += " AND state = ?"
        args.append(state)
    if device:
        sql += " AND device = ?"
        args.append(device)
    if since:
        sql += " AND created_at >= ?"
        args.append(since)
    sql += " ORDER BY created_at DESC LIMIT ?"
    args.append(limit)
    return [dict(r) for r in db.execute(sql, args)]


def nudge_state(db, nudge_id, state, *, now=None):
    db.execute("UPDATE nudges SET state = ?, shown_at = COALESCE(?, shown_at) WHERE id = ?",
               (state, now, nudge_id))


# ---------- briefings (section 8.6) ----------
def briefing_put(db, now, *, day, text, source_ids, quality, audio_sha256=None, audio_ms=None):
    db.execute(
        """INSERT INTO briefings (day, text, audio_sha256, audio_ms, source_ids, quality, created_at)
           VALUES (?, ?, ?, ?, ?, ?, ?)
           ON CONFLICT(day) DO UPDATE SET text = excluded.text, audio_sha256 = excluded.audio_sha256,
             audio_ms = excluded.audio_ms, source_ids = excluded.source_ids, quality = excluded.quality,
             created_at = excluded.created_at""",
        (day, text, audio_sha256, audio_ms, json.dumps(source_ids), quality, now()))
    return briefing_get(db, day)


def briefing_get(db, day):
    r = db.execute("SELECT * FROM briefings WHERE day = ?", (day,)).fetchone()
    if not r:
        return None
    r = dict(r)
    r["source_ids"] = json.loads(r["source_ids"])
    return r


def briefing_latest(db):
    r = db.execute("SELECT * FROM briefings ORDER BY day DESC LIMIT 1").fetchone()
    if not r:
        return None
    r = dict(r)
    r["source_ids"] = json.loads(r["source_ids"])
    return r


# ---------- schedules (section 8.2, "check-in is due") ----------
def schedule_put(db, now, *, due_at, job_kind, payload, reason, created_by):
    row = {"id": _id(), "due_at": due_at, "job_kind": job_kind, "payload": json.dumps(payload, sort_keys=True),
           "reason": reason, "created_by": created_by, "fired_at": None, "cancelled_at": None}
    db.execute("""INSERT INTO schedules (id, due_at, job_kind, payload, reason, created_by, fired_at, cancelled_at)
                  VALUES (:id, :due_at, :job_kind, :payload, :reason, :created_by, :fired_at, :cancelled_at)""",
               row)
    return row


def schedules_due(db, now):
    out = []
    for r in db.execute("SELECT * FROM schedules WHERE fired_at IS NULL AND cancelled_at IS NULL AND due_at <= ?",
                        (now(),)):
        r = dict(r)
        r["payload"] = json.loads(r["payload"])
        out.append(r)
    return out


def schedule_fired(db, schedule_id, now):
    db.execute("UPDATE schedules SET fired_at = ? WHERE id = ?", (now(), schedule_id))


# ---------- edges, contradictions, drafts (the agent's own writes) ----------
def edge_put(db, now, actor, *, src_type, src_id, dst_type, dst_id, relation, reason=None, weight=1.0):
    existing = db.execute(
        """SELECT id FROM edges WHERE src_type = ? AND src_id = ? AND dst_type = ? AND dst_id = ?
           AND relation = ? AND deleted_at IS NULL""",
        (src_type, src_id, dst_type, dst_id, relation)).fetchone()
    if existing:
        return dict(existing)
    edge = {"id": _id(), "src_type": src_type, "src_id": src_id, "dst_type": dst_type, "dst_id": dst_id,
            "relation": relation, "weight": weight, "reason": reason, "created_by": actor, "created_at": now()}
    db.execute(
        """INSERT INTO edges (id, src_type, src_id, dst_type, dst_id, relation, weight, reason, created_by, created_at)
           VALUES (:id, :src_type, :src_id, :dst_type, :dst_id, :relation, :weight, :reason, :created_by, :created_at)""",
        edge)
    return edge


def edge_delete(db, edge_id):
    """Undo of link_items: the row stays (append-only), the link stops counting."""
    db.execute("UPDATE edges SET deleted_at = datetime('now') WHERE id = ?", (edge_id,))


def contradiction_put(db, now, *, subject_type, subject_id, principle_id, principle_version,
                      quote_new, quote_old, confidence):
    """The UNIQUE constraint is the 'never raised twice' rule of section 8.7."""
    row = {"id": _id(), "subject_type": subject_type, "subject_id": subject_id,
           "principle_id": principle_id, "principle_version": principle_version,
           "quote_new": quote_new, "quote_old": quote_old, "confidence": confidence,
           "state": "open", "created_at": now(), "resolved_at": None}
    try:
        db.execute(
            """INSERT INTO contradictions (id, subject_type, subject_id, principle_id, principle_version,
                          quote_new, quote_old, confidence, state, created_at, resolved_at)
               VALUES (:id, :subject_type, :subject_id, :principle_id, :principle_version,
                       :quote_new, :quote_old, :confidence, :state, :created_at, :resolved_at)""", row)
    except Exception:                                # the same pair is never raised twice
        return None
    return row


def contradictions(db, *, state=None, subject_id=None, principle_id=None):
    sql, args = "SELECT * FROM contradictions WHERE 1=1", []
    if state:
        sql += " AND state = ?"
        args.append(state)
    if subject_id:
        sql += " AND subject_id = ?"
        args.append(subject_id)
    if principle_id:
        sql += " AND principle_id = ?"
        args.append(principle_id)
    return [dict(r) for r in db.execute(sql + " ORDER BY created_at DESC", args)]


def contradiction_resolve(db, now, contradiction_id, state):
    db.execute("UPDATE contradictions SET state = ?, resolved_at = ? WHERE id = ?",
               (state, now(), contradiction_id))


def draft_put(db, now, *, actor, kind, title, body, seed_id=None, artifact_id=None):
    """A draft stays in the database until the owner clicks Export (section 8.5)."""
    row = {"id": artifact_id or _id(), "seed_id": seed_id, "kind": kind, "title": title,
           "body": body, "created_by": actor, "created_at": now()}
    db.execute(
        """INSERT INTO artifacts (id, seed_id, kind, title, body, created_by, created_at)
           VALUES (:id, :seed_id, :kind, :title, :body, :created_by, :created_at)""",
        row)
    return row


def draft_list(db, *, title=None, kind=None):
    rows = db.execute("SELECT * FROM artifacts ORDER BY created_at").fetchall()
    out = [dict(r) for r in rows]
    if title is not None:
        out = [r for r in out if r.get("title") == title]
    if kind is not None:
        out = [r for r in out if r.get("kind") == kind]
    return out
