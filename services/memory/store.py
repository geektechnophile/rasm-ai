"""Every write to the database. Each function runs inside one vault.tx(), so it is saved completely or not at all."""
import json

from common.errors import Fault
from common.merge import apply_op
from common.util import now, uuid7

# Which fields an edit may touch. These names go into SQL, so anything else is refused.
EDITABLE = {"thought_seeds": {"source_device", "domain", "captured_at", "transcript", "status", "status_changed_at",
                              "last_touched_at", "energy_state", "deleted_at"},
            "goals": {"title", "domain", "area", "cadence_days", "target_date", "status"}}
LIVE_TEXT = {      # record type: the text that search may find
    "thought_seeds": "SELECT id, transcript AS text FROM thought_seeds WHERE deleted_at IS NULL AND transcript <> ''",
    "principles": """SELECT p.id, v.statement || COALESCE(' Because: ' || v.rationale, '') AS text
                     FROM principles p JOIN principle_versions v ON v.principle_id = p.id AND v.version = p.current_version
                     WHERE p.retired_at IS NULL""",
    "messages": "SELECT id, text FROM messages",
    "goals": "SELECT id, title AS text FROM goals WHERE deleted_at IS NULL",
}


def live_text(db, entity, record_id):
    """The current text of one record, or None once it is deleted, retired or forgotten."""
    row = db.execute(f"SELECT text FROM ({LIVE_TEXT[entity]}) WHERE id = ?", (record_id,)).fetchone()
    return row["text"] if row else None


def _index_words(db, entity, record_id, new=False):
    if not new:                                   # reads the whole index, so skip it for new records
        db.execute("DELETE FROM search_fts WHERE entity_id = ?", (record_id,))
    if text := live_text(db, entity, record_id):
        db.execute("INSERT INTO search_fts (entity, entity_id, body) VALUES (?,?,?)", (entity, record_id, text))


def log_op(db, clock, device_id, entity, record_id, fields):
    """Adds the edit to the append-only log and returns it."""
    op = {"op_id": uuid7(), "device_id": device_id, "hlc": clock.tick(), "entity": entity, "entity_id": record_id,
          "fields": fields}
    db.execute("INSERT INTO ops (op_id, device_id, hlc, entity, entity_id, fields, received_at) VALUES (?,?,?,?,?,?,?)",
               (*list(op.values())[:5], json.dumps(fields), now()))
    return op


def save_edit(db, op):
    """Merges one logged edit into its record: for each field, the newest edit wins, in whatever order they arrive."""
    entity, record_id = op["entity"], op["entity_id"]
    if unknown := set(op["fields"]) - EDITABLE.get(entity, set()):
        raise Fault("E_VALIDATION", f"These fields cannot be edited: {', '.join(sorted(unknown))}")
    old = db.execute(f"SELECT deleted_at FROM {entity} WHERE id = ?", (record_id,)).fetchone()
    if old and old["deleted_at"]:
        return                                    # forgotten records stay forgotten, even if an old edit arrives late
    clocks = {(entity, record_id, r["field"]): r["hlc"] for r in
              db.execute("SELECT field, hlc FROM field_clock WHERE entity = ? AND entity_id = ?", (entity, record_id))}
    rows = {}
    apply_op(rows, clocks, op)
    won = rows.get((entity, record_id), {})
    if not won:
        return
    db.executemany("INSERT OR REPLACE INTO field_clock VALUES (?,?,?,?)",
                   [(entity, record_id, field, op["hlc"]) for field in won])
    if old:
        db.execute(f"UPDATE {entity} SET {', '.join(f'{f} = ?' for f in won)}, sync_version = sync_version + 1 WHERE id = ?",
                   (*won.values(), record_id))
    else:
        db.execute(f"INSERT INTO {entity} (id, {', '.join(won)}) VALUES (?{',?' * len(won)})", (record_id, *won.values()))
    _index_words(db, entity, record_id, new=not old)


# ---------- ideas ----------
def add_idea(db, clock, device, text, domain="mixed"):
    at, record_id = now(), uuid7()
    save_edit(db, log_op(db, clock, device["id"], "thought_seeds", record_id, {
        "source_device": device["tier"], "domain": domain, "captured_at": at, "transcript": text, "status": "seed",
        "status_changed_at": at, "last_touched_at": at}))
    return record_id


def edit_idea(db, clock, device, record_id, changes):
    if not live_text(db, "thought_seeds", record_id):
        raise Fault("E_NOT_FOUND", "There is no such idea.")
    at = now()
    fields = {**changes, "last_touched_at": at}
    if "status" in changes:
        fields["status_changed_at"] = at
    save_edit(db, log_op(db, clock, device["id"], "thought_seeds", record_id, fields))


# ---------- principles: a change adds a version, nothing is overwritten ----------
def save_principle(db, clock, device, statement, kind="principle", domain="mixed", rationale=None, record_id=None):
    at = now()
    if record_id is None:
        record_id, version = uuid7(), 1
        db.execute("INSERT INTO principles (id, kind, domain, current_version, created_at) VALUES (?,?,?,1,?)",
                   (record_id, kind, domain, at))
    else:
        old = db.execute("SELECT current_version FROM principles WHERE id = ? AND retired_at IS NULL", (record_id,)).fetchone()
        if not old:
            raise Fault("E_NOT_FOUND", "There is no such principle.")
        version = old["current_version"] + 1
        db.execute("UPDATE principle_versions SET valid_to = ? WHERE principle_id = ? AND valid_to IS NULL", (at, record_id))
        db.execute("UPDATE principles SET current_version = ?, kind = ?, domain = ? WHERE id = ?",
                   (version, kind, domain, record_id))
    db.execute("INSERT INTO principle_versions (principle_id, version, statement, rationale, valid_from) VALUES (?,?,?,?,?)",
               (record_id, version, statement, rationale, at))
    log_op(db, clock, device["id"], "principles", record_id, {
        "version": version, "kind": kind, "domain": domain, "statement": statement, "rationale": rationale})
    _index_words(db, "principles", record_id, new=version == 1)
    return record_id, version


def retire_principle(db, clock, device, record_id):
    at = now()
    if not db.execute("UPDATE principles SET retired_at = ? WHERE id = ? AND retired_at IS NULL", (at, record_id)).rowcount:
        raise Fault("E_NOT_FOUND", "There is no such principle.")
    log_op(db, clock, device["id"], "principles", record_id, {"retired_at": at})
    _index_words(db, "principles", record_id)


# ---------- goals: what the interview and the dashboard record ----------
def add_goal(db, clock, device, title, domain, area=None, cadence_days=7, target_date=None):
    at, record_id = now(), uuid7()
    db.execute("""INSERT INTO goals (id, title, domain, area, cadence_days, target_date, created_at)
                  VALUES (?,?,?,?,?,?,?)""",
               (record_id, title, domain, area, cadence_days, target_date, at))
    log_op(db, clock, device["id"], "goals", record_id,
           {"title": title, "domain": domain, "area": area, "cadence_days": cadence_days, "target_date": target_date})
    return record_id


def edit_goal(db, clock, device, record_id, changes):
    if not db.execute("SELECT 1 FROM goals WHERE id = ? AND deleted_at IS NULL", (record_id,)).fetchone():
        raise Fault("E_NOT_FOUND", "There is no such goal.")
    save_edit(db, log_op(db, clock, device["id"], "goals", record_id, changes))


def list_goals(db):
    return [dict(r) for r in db.execute(
        "SELECT id, title, domain, area, cadence_days, target_date, status, created_at FROM goals "
        "WHERE deleted_at IS NULL ORDER BY created_at")]


def circular_ideas(db, days=3):
    """Ideas talked about on `days` different days that are still not started (section 8.2)."""
    touched = {r["entity_id"] for r in db.execute(
        """SELECT entity_id FROM ops WHERE entity = 'thought_seeds'
           GROUP BY entity_id HAVING COUNT(DISTINCT substr(received_at, 1, 10)) >= ?""", (days,))}
    live = {r["id"] for r in db.execute(
        "SELECT id FROM thought_seeds WHERE deleted_at IS NULL AND status IN ('seed','active','stalled')")}
    return touched & live


# ---------- conversation: written once and never edited, so it needs no edit log ----------
def add_message(db, role, text, session_id=None, device="laptop", persona=None, energy_state=None):
    at, record_id = now(), uuid7()
    if session_id is None:
        session_id = uuid7()
        db.execute("INSERT INTO sessions (id, device, started_at) VALUES (?,?,?)", (session_id, device, at))
    elif not db.execute("SELECT 1 FROM sessions WHERE id = ?", (session_id,)).fetchone():
        raise Fault("E_NOT_FOUND", "There is no such conversation.")
    db.execute("INSERT INTO messages (id, session_id, role, persona, text, energy_state, created_at) VALUES (?,?,?,?,?,?,?)",
               (record_id, session_id, role, persona, text, json.dumps(energy_state) if energy_state else None, at))
    _index_words(db, "messages", record_id, new=True)
    return session_id, record_id


# ---------- "forget this" ----------
def forget_idea(db, clock, device, seed_id):
    """Removes an idea's words from the database. The caller then deletes its vectors (and later its audio)."""
    if not db.execute("SELECT 1 FROM thought_seeds WHERE id = ? AND deleted_at IS NULL", (seed_id,)).fetchone():
        raise Fault("E_NOT_FOUND", "There is no such idea.")
    at = now()
    db.execute("UPDATE ops SET fields = '{}' WHERE entity = 'thought_seeds' AND entity_id = ?", (seed_id,))
    db.execute("UPDATE thought_seeds SET transcript = NULL, audio_sha256 = NULL, energy_state = NULL WHERE id = ?", (seed_id,))
    thread = "(SELECT thread_id FROM thought_seeds WHERE id = ?)"
    for query in ("DELETE FROM artifacts WHERE seed_id = ?", "DELETE FROM progress_events WHERE seed_id = ?",
                  "DELETE FROM contradictions WHERE subject_id = ?", "DELETE FROM proposals WHERE target_id = ?",
                  "DELETE FROM edges WHERE ? IN (src_id, dst_id)",
                  "DELETE FROM briefings WHERE EXISTS (SELECT 1 FROM json_each(source_ids) WHERE value = ?)",
                  f"DELETE FROM debate_packs WHERE thread_id = {thread}",
                  f"UPDATE threads SET summary = NULL WHERE id = {thread}"):    # rewritten by the next Dream Cycle
        db.execute(query, (seed_id,))
    # This edit also tells the phone and watch to erase their copies.
    save_edit(db, log_op(db, clock, device["id"], "thought_seeds", seed_id, {"deleted_at": at, "last_touched_at": at}))


def forget_conversation(db, session_id):
    """Deletes a conversation. Returns the ids whose vectors must go too."""
    gone = [r["id"] for r in db.execute("SELECT id FROM messages WHERE session_id = ?", (session_id,))]
    if not db.execute("SELECT 1 FROM sessions WHERE id = ?", (session_id,)).fetchone():
        raise Fault("E_NOT_FOUND", "There is no such conversation.")
    for message_id in gone:
        db.execute("DELETE FROM search_fts WHERE entity_id = ?", (message_id,))
        db.execute("DELETE FROM progress_events WHERE message_id = ?", (message_id,))
    db.execute("DELETE FROM messages WHERE session_id = ?", (session_id,))
    db.execute("DELETE FROM sessions WHERE id = ?", (session_id,))
    return gone
