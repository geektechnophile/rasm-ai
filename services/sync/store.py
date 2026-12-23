"""The sync store: devices, one-time pairings, the per-field clocks, the edit log and blobs.

The merge rule of section 13.3 lives here. Every edit carries a stamp (time, counter,
device id); for each field the newest stamp wins. The result is the same in any order,
and sending something twice is harmless. The older text stays in the append-only log.
"""
import hashlib
import json
import os
import secrets
import sqlite3
import time
from datetime import datetime, timezone


def now_iso():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def stamp_key(stamp):
    """Total order over stamps: time first, then counter, then device id."""
    return (stamp.get("time", ""), int(stamp.get("counter", 0)), stamp.get("device", ""))


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class Store:
    def __init__(self, path="/data/sync/sync.db"):
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        self.path = path
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS devices (
                id TEXT PRIMARY KEY, kind TEXT, name TEXT, token_hash TEXT UNIQUE,
                created_at TEXT, removed_at TEXT);
            CREATE TABLE IF NOT EXISTS pairings (
                id TEXT PRIMARY KEY, kind TEXT, code TEXT UNIQUE, expires_at TEXT,
                used INTEGER DEFAULT 0, created_at TEXT);
            CREATE TABLE IF NOT EXISTS edit_log (
                rev INTEGER PRIMARY KEY AUTOINCREMENT, edit_id TEXT, ref_type TEXT, ref_id TEXT,
                field TEXT, value TEXT, stamp_time TEXT, stamp_counter INTEGER, stamp_device TEXT,
                accepted INTEGER, reason TEXT, created_at TEXT);
            CREATE TABLE IF NOT EXISTS field_clocks (
                ref_type TEXT, ref_id TEXT, field TEXT,
                stamp_time TEXT, stamp_counter INTEGER, stamp_device TEXT,
                PRIMARY KEY (ref_type, ref_id, field));
            CREATE TABLE IF NOT EXISTS refmap (client_ref TEXT PRIMARY KEY, server_id TEXT);
            CREATE TABLE IF NOT EXISTS blobs (sha256 TEXT PRIMARY KEY, data BLOB, len INTEGER, created_at TEXT);
        """)
        self.db.commit()

    # ---- devices and pairing (sections 13.2) ----

    def pairing_create(self, kind):
        pid, code = secrets.token_hex(8), f"{secrets.randbelow(1000000):06d}"
        expires = datetime.now(timezone.utc).timestamp() + 300  # one code, five minutes
        self.db.execute("INSERT INTO pairings (id, kind, code, expires_at, created_at) VALUES (?,?,?,?,?)",
                        (pid, kind, code, datetime.fromtimestamp(expires, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z", now_iso()))
        self.db.commit()
        return {"id": pid, "kind": kind, "code": code, "expires_in": 300}

    def pairing_list(self):
        rows = self.db.execute("SELECT id, kind, code, expires_at, used FROM pairings ORDER BY created_at DESC").fetchall()
        return [dict(r) for r in rows]

    def pairing_use(self, code):
        row = self.db.execute("SELECT * FROM pairings WHERE code=? AND used=0", (code,)).fetchone()
        if not row:
            return None
        if row["expires_at"] < now_iso():
            return None
        self.db.execute("UPDATE pairings SET used=1 WHERE id=?", (row["id"],))
        self.db.commit()
        return dict(row)

    def device_add(self, kind, name):
        token = secrets.token_urlsafe(32)
        did = secrets.token_hex(8)
        self.db.execute("INSERT INTO devices (id, kind, name, token_hash, created_at) VALUES (?,?,?,?,?)",
                        (did, kind, name, sha256_hex(token.encode()), now_iso()))
        self.db.commit()
        return {"device_id": did, "token": token}

    def device_for(self, token):
        row = self.db.execute("SELECT * FROM devices WHERE token_hash=? AND removed_at IS NULL",
                              (sha256_hex((token or "").encode()),)).fetchone()
        return dict(row) if row else None

    def devices(self):
        rows = self.db.execute("SELECT id, kind, name, created_at, removed_at FROM devices ORDER BY created_at").fetchall()
        return [dict(r) for r in rows]

    def device_remove(self, device_id):
        self.db.execute("UPDATE devices SET removed_at=? WHERE id=? AND removed_at IS NULL", (now_iso(), device_id))
        self.db.commit()

    # ---- the merge rule (section 13.3) ----

    def merge(self, edit, apply_fn):
        """Record the edit and apply it only if its stamp is the newest for the field.

        Returns ("accepted"|"already"|"refused", reason). apply_fn(edit) does the writing.
        An edit more than five minutes in the future is refused as E_CLOCK_SKW and the
        device keeps it.
        """
        stamp = edit.get("stamp") or {}
        try:
            t = datetime.fromisoformat(str(stamp.get("time", "")).replace("Z", "+00:00")).timestamp()
        except ValueError:
            return "refused", "E_BAD_STAMP"
        if t > time.time() + 300:
            return "refused", "E_CLOCK_SKEW"
        ref_type, ref_id, field = edit["ref"]["type"], edit["ref"]["id"], edit["field"]
        key = (ref_type, ref_id, field)
        row = self.db.execute("SELECT * FROM field_clocks WHERE ref_type=? AND ref_id=? AND field=?",
                              key).fetchone()
        current = {"time": row["stamp_time"], "counter": row["stamp_counter"], "device": row["stamp_device"]} if row else None
        if current is not None:
            if stamp_key(stamp) == stamp_key(current):
                self._log(edit, 1, "already")
                return "already", None
            if stamp_key(stamp) < stamp_key(current):
                self._log(edit, 0, "E_OLDER")
                return "refused", "E_OLDER"
        # the newest stamp wins
        self.db.execute("INSERT OR REPLACE INTO field_clocks VALUES (?,?,?,?,?,?)",
                        (ref_type, ref_id, field, stamp.get("time", ""), int(stamp.get("counter", 0)), stamp.get("device", "")))
        reason = None
        try:
            apply_fn(edit)
        except Exception as exc:                       # a refused apply keeps the clock honest
            reason = f"E_APPLY: {exc}"
            self.db.execute("UPDATE field_clocks SET stamp_time=?, stamp_counter=?, stamp_device=? " +
                            "WHERE ref_type=? AND ref_id=? AND field=?",
                            ("", 0, "", ref_type, ref_id, field))
        self._log(edit, 0 if reason else 1, reason)
        self.db.commit()
        return ("refused", reason) if reason else ("accepted", None)

    def _log(self, edit, accepted, reason):
        stamp = edit.get("stamp") or {}
        self.db.execute("""INSERT INTO edit_log (edit_id, ref_type, ref_id, field, value,
                           stamp_time, stamp_counter, stamp_device, accepted, reason, created_at)
                           VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                        (edit.get("id"), edit["ref"]["type"], edit["ref"]["id"], edit["field"],
                         json.dumps(edit.get("value")), stamp.get("time", ""), int(stamp.get("counter", 0)),
                         stamp.get("device", ""), accepted, reason, now_iso()))
        self.db.commit()

    def log_since(self, rev, limit=500):
        rows = self.db.execute("SELECT * FROM edit_log WHERE rev>? AND accepted=1 ORDER BY rev LIMIT ?",
                               (rev, limit)).fetchall()
        edits = []
        for r in rows:
            edits.append({"rev": r["rev"], "id": r["edit_id"], "ref": {"type": r["ref_type"], "id": r["ref_id"]},
                          "field": r["field"], "value": json.loads(r["value"]),
                          "stamp": {"time": r["stamp_time"], "counter": r["stamp_counter"], "device": r["stamp_device"]}})
        last = self.db.execute("SELECT MAX(rev) AS m FROM edit_log").fetchone()["m"] or 0
        return {"rev": last, "edits": edits}

    def log_all(self):
        rows = self.db.execute("SELECT * FROM edit_log ORDER BY rev").fetchall()
        return [dict(r) for r in rows]

    # ---- refmap and blobs (section 13.4) ----

    def map_ref(self, client_ref, server_id):
        self.db.execute("INSERT OR REPLACE INTO refmap VALUES (?,?)", (client_ref, server_id))
        self.db.commit()

    def resolve_ref(self, ref_id):
        row = self.db.execute("SELECT server_id FROM refmap WHERE client_ref=?", (ref_id,)).fetchone()
        return row["server_id"] if row else ref_id

    def blob_put(self, data: bytes):
        sha = sha256_hex(data)
        self.db.execute("INSERT OR REPLACE INTO blobs VALUES (?,?,?,?)", (sha, data, len(data), now_iso()))
        self.db.commit()
        return sha

    def blob_get(self, sha):
        row = self.db.execute("SELECT data FROM blobs WHERE sha256=?", (sha,)).fetchone()
        return row["data"] if row else None

    def blob_has(self, sha):
        return self.db.execute("SELECT 1 FROM blobs WHERE sha256=?", (sha,)).fetchone() is not None
