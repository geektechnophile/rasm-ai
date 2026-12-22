"""The dual-domain progress engine (design document, section 10.4).

The LLM only proposes items; this code decides. An item survives only when its quote really
is in your message, is matched to a goal, and reaches the confidence gate. Everything else the
dashboard asks you about. Conflicts between work and personal goals are plain rules here, never
the LLM, and the Idea-to-Action Scoreboard reads the same tables.
"""
import json
import math
import re
from datetime import datetime, timedelta, timezone

from common.errors import Fault
from common.util import now, uuid7

WORKING = re.compile(r"\b(i'?m working on|working on|started|building|draft(?:ed|ing)|making progress on|on it)\b", re.I)
FINISHED = re.compile(r"\b(finished|shipped|it'?s done|all done|completed|wrapped up|launched|released)\b", re.I)
RECOVERY = re.compile(r"sleep|fitness|recovery|rest|health|run|gym|workout", re.I)


# ---------- intake: what the LLM said, checked by code ----------
def intake(db, cfg, embed, text, items, message_id=None, seed_ids=()):
    """Keeps only what is true and confident. Returns what was logged and what you must confirm."""
    logged, ask = [], []
    for item in items:
        if item["quote"] not in text:                  # section 10.4, rule 2: no quote, no item
            continue
        goal_id = match_goal(db, cfg, embed, item)
        confidence = float(item["confidence"])
        confirmed = 1 if confidence >= cfg["progress"]["auto_confirm_confidence"] else 0
        record_id = uuid7()
        db.execute("""INSERT INTO progress_events
                      (id, goal_id, domain, kind, text, quote, message_id, confidence, confirmed, created_at)
                      VALUES (?,?,?,?,?,?,?,?,?,?)""",
                   (record_id, goal_id, item["domain"], item["kind"], item["text"], item["quote"],
                    message_id, confidence, confirmed, now()))
        (logged if confirmed else ask).append({**item, "id": record_id, "goal_id": goal_id})
    apply_transitions(db, text, seed_ids)
    find_conflicts(db, cfg)
    return {"logged": logged, "needs_asking": ask}


def match_goal(db, cfg, embed, item):
    """A goal is chosen by meaning first, then by shared words. None when nothing is close."""
    goals = [dict(r) for r in db.execute("SELECT id, title, area FROM goals WHERE deleted_at IS NULL")]
    if not goals:
        return None
    needle = f"{item.get('goal_hint') or ''} {item['text']}".strip()
    vectors = embed([needle] + [f"{g['title']} {g['area'] or ''}" for g in goals])
    best, best_score = None, cfg["progress"]["goal_match_similarity"]
    for goal, vector in zip(goals, vectors[1:]):
        score = cosine(vectors[0], vector)
        if score >= best_score:
            best, best_score = goal["id"], score
    return best


def cosine(a, b):
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a)) or 1.0
    nb = math.sqrt(sum(y * y for y in b)) or 1.0
    return dot / (na * nb)


# ---------- the Idea-to-Action transitions (section 10.4 table) ----------
def apply_transitions(db, text, seed_ids):
    if len(seed_ids) != 1:               # only when the message is clearly about one idea
        return
    for seed_id in seed_ids:
        row = db.execute("SELECT status FROM thought_seeds WHERE id = ? AND deleted_at IS NULL",
                         (seed_id,)).fetchone()
        if not row:
            continue
        status = row["status"]
        if status in ("seed", "active", "stalled") and FINISHED.search(text):
            _set_status(db, seed_id, "shipped")
        elif status in ("seed", "stalled") and WORKING.search(text):
            _set_status(db, seed_id, "active")


def _set_status(db, seed_id, status):
    at = now()
    db.execute("UPDATE thought_seeds SET status = ?, status_changed_at = ?, last_touched_at = ?, "
               "sync_version = sync_version + 1 WHERE id = ?", (status, at, at, seed_id))
    # status_history takes care of itself: the schema trigger writes every status change.


def sweep_stalled(db, days=14):
    """`active` but nothing happened for N days becomes `stalled` (section 10.4)."""
    cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    for row in db.execute("SELECT id FROM thought_seeds WHERE status = 'active' AND deleted_at IS NULL "
                          "AND last_touched_at < ?", (cutoff,)).fetchall():
        _set_status(db, row["id"], "stalled")


# ---------- conflicts between work and personal goals: plain rules only ----------
def find_conflicts(db, cfg):
    rules = cfg["progress"]["conflicts"]
    found = _late_work_vs_recovery(db, rules) + _deadline_clash(db, rules) + _one_sided_fortnight(db, rules)
    for rule, personal, professional, evidence in found:
        already = db.execute("SELECT 1 FROM domain_conflicts WHERE rule = ? AND resolved_at IS NULL "
                             "AND evidence = ?", (rule, json.dumps(evidence))).fetchone()
        if not already:
            db.execute("INSERT INTO domain_conflicts (id, rule, personal_goal_id, professional_goal_id, "
                       "evidence, created_at) VALUES (?,?,?,?,?,?)",
                       (uuid7(), rule, personal, professional, json.dumps(evidence), now()))
    return found


def _days(items, since):
    return {i["created_at"][:10] for i in items if i["created_at"] >= since}


def _late_work_vs_recovery(db, rules):
    week = _since(days=7)
    work = [dict(r) for r in db.execute(
        "SELECT created_at FROM progress_events WHERE domain = 'professional' AND created_at >= ?", (week,))]
    late_days = {i["created_at"][:10] for i in work if i["created_at"][11:16] >= rules["late_after"]}
    if len(late_days) < rules["late_days_per_week"]:
        return []
    goals = db.execute("SELECT id, title, area FROM goals WHERE deleted_at IS NULL AND domain = 'personal'").fetchall()
    for goal in goals:
        if RECOVERY.search(f"{goal['title']} {goal['area'] or ''}"):
            wins = db.execute("SELECT 1 FROM progress_events WHERE goal_id = ? AND kind = 'win' "
                              "AND created_at >= ?", (goal["id"], week)).fetchone()
            if not wins:
                evidence = {"late_days": sorted(late_days), "goal": goal["title"]}
                return [("late_work_vs_recovery", goal["id"], None, evidence)]
    return []


def _deadline_clash(db, rules):
    weeks = {}
    for row in db.execute("SELECT id, domain, target_date FROM goals WHERE deleted_at IS NULL "
                          "AND target_date IS NOT NULL").fetchall():
        day = datetime.fromisoformat(row["target_date"][:10]).isocalendar()[:2]   # the target's week
        weeks.setdefault(day, []).append(dict(row))
    out = []
    for day, goals in weeks.items():
        if len(goals) > rules["deadlines_per_week"] and len({g["domain"] for g in goals}) > 1:
            personal = next((g["id"] for g in goals if g["domain"] == "personal"), None)
            professional = next((g["id"] for g in goals if g["domain"] == "professional"), None)
            out.append(("deadline_clash", personal, professional,
                        {"week_of": f"{day[0]}-W{day[1]}", "goals": [g["id"] for g in goals]}))
    return out


def _one_sided_fortnight(db, rules):
    since = _since(days=rules["one_sided_days"])
    wins = {"personal": [], "professional": []}
    for row in db.execute("SELECT domain, created_at FROM progress_events WHERE kind = 'win' "
                          "AND created_at >= ?", (since,)).fetchall():
        wins[row["domain"]].append({"created_at": row["created_at"]})
    out = []
    for empty, full in (("personal", "professional"), ("professional", "personal")):
        if not wins[empty] and len(wins[full]) >= rules["one_sided_wins"]:
            evidence = {"days": rules["one_sided_days"], "empty": empty, "wins_in": full}
            out.append(("one_sided_fortnight", None, None, evidence))
    return out


def _since(days):
    return (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%S.000Z")


# ---------- the Idea-to-Action Scoreboard ----------
def scoreboard(db, cfg):
    sweep_stalled(db, cfg["progress"]["seed_stalled_days"])
    pipeline = {status: 0 for status in ("seed", "active", "stalled", "shipped", "archived")}
    for row in db.execute("SELECT status, COUNT(*) AS n FROM thought_seeds WHERE deleted_at IS NULL "
                          "GROUP BY status").fetchall():
        pipeline[row["status"]] = row["n"]
    wins = {"personal": 0, "professional": 0}
    for row in db.execute("SELECT domain, COUNT(*) AS n FROM progress_events WHERE kind = 'win' "
                          "GROUP BY domain").fetchall():
        wins[row["domain"]] = row["n"]
    goals = [dict(r) for r in db.execute(
        """SELECT g.id, g.title, g.domain, g.status, g.target_date,
                  (SELECT COUNT(*) FROM progress_events p WHERE p.goal_id = g.id AND p.confirmed = 1) AS wins,
                  (SELECT MAX(created_at) FROM progress_events p WHERE p.goal_id = g.id) AS last_touch
           FROM goals g WHERE g.deleted_at IS NULL ORDER BY g.created_at""")]
    conflicts = [dict(r) for r in db.execute(
        "SELECT id, rule, evidence, created_at FROM domain_conflicts WHERE resolved_at IS NULL")]
    for conflict in conflicts:
        conflict["evidence"] = json.loads(conflict["evidence"])
    return {"pipeline": pipeline, "wins": wins, "goals": goals, "conflicts": conflicts}


def pending(db):
    return [dict(r) for r in db.execute(
        "SELECT id, kind, domain, text, quote, confidence, created_at FROM progress_events "
        "WHERE confirmed = 0 AND resolved_at IS NULL ORDER BY created_at")]


def decide(db, record_id, accept):
    row = db.execute("SELECT id FROM progress_events WHERE id = ? AND resolved_at IS NULL", (record_id,)).fetchone()
    if not row:
        raise Fault("E_NOT_FOUND", "There is no such progress item.")
    if accept:
        db.execute("UPDATE progress_events SET confirmed = 1 WHERE id = ?", (record_id,))
    else:
        db.execute("UPDATE progress_events SET resolved_at = ? WHERE id = ?", (now(), record_id))


# ---------- energy samples: your own normal over the last 14 days (section 11.2) ----------
def save_sample(db, at, wpm, pause_share, pitch_sd):
    db.execute("INSERT INTO energy_samples (id, at, wpm, pause_share, pitch_sd) VALUES (?,?,?,?,?)",
               (uuid7(), at, wpm, pause_share, pitch_sd))


def energy_baseline(db, cfg):
    e = cfg["energy"]
    since = (datetime.now(timezone.utc) - timedelta(days=e["baseline_days"])).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    rows = [dict(r) for r in db.execute("SELECT wpm, pause_share, pitch_sd FROM energy_samples "
                                        "WHERE at >= ? ORDER BY at DESC", (since,))]
    if len(rows) < e["min_samples"]:
        return {**e["defaults"], "from_samples": len(rows)}
    return {"wpm": median([r["wpm"] for r in rows]),
            "pause_share": median([r["pause_share"] for r in rows]),
            "pitch_sd": median([r["pitch_sd"] for r in rows]),
            "from_samples": len(rows)}


def median(values):
    values = sorted(values)
    middle = len(values) // 2
    return values[middle] if len(values) % 2 else (values[middle - 1] + values[middle]) / 2
