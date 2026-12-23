"""Keys and the encrypted database. Nothing can be read until the owner hands over the master key."""
import base64, hashlib, json, os, secrets, threading
from contextlib import contextmanager
from pathlib import Path

import sqlcipher3.dbapi2 as sql
from cryptography.hazmat.primitives.hashes import SHA256
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from common.errors import Fault
from common.merge import HybridClock
from common.util import now, uuid7

SCHEMA_VERSION = 3
# Recovery code: 32 key bytes + 3 check bytes in Crockford's alphabet, which has no I, L, O or U to misread.
TO_PAPER = str.maketrans("ABCDEFGHIJKLMNOPQRSTUVWXYZ234567", "0123456789ABCDEFGHJKMNPQRSTVWXYZ")
FROM_PAPER = str.maketrans("0123456789ABCDEFGHJKMNPQRSTVWXYZ" + "OIL", "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567" + "ABB")


def derive(master, purpose):
    """One separate key for each use, all from the one master key."""
    return HKDF(SHA256(), length=32, salt=None, info=f"jarvis/{purpose}/v1".encode()).derive(master)


def to_recovery_code(master):
    text = base64.b32encode(master + hashlib.sha256(master).digest()[:3]).decode().translate(TO_PAPER)
    return "-".join(text[i:i + 7] for i in range(0, 56, 7))


def from_recovery_code(code):
    text = "".join(c for c in code.upper() if c.isalnum()).translate(FROM_PAPER)
    try:
        raw = base64.b32decode(text)
    except ValueError:
        raw = b""
    if len(raw) != 35 or hashlib.sha256(raw[:32]).digest()[:3] != raw[32:]:
        raise Fault("E_AUTH", "This recovery code has a typing mistake. Check it against the paper.")
    return raw[:32]


def open_db(path, key):
    """Opens an encrypted file with a raw 256-bit key. A wrong key fails on the first read."""
    db = sql.connect(str(path), check_same_thread=False, timeout=10)
    db.row_factory = sql.Row
    db.execute(f"PRAGMA key = \"x'{key.hex()}'\"")
    # No readable temp files, deleted rows are overwritten, and errors reach us as exceptions, not as log noise.
    for setting in ("temp_store = MEMORY", "foreign_keys = ON", "secure_delete = ON", "cipher_log_level = NONE"):
        db.execute(f"PRAGMA {setting}")
    return db


def problems(db):
    """Empty list = healthy. Two checks, because each one misses damage that the other finds."""
    try:
        found = [r[0] for r in db.execute("PRAGMA cipher_integrity_check")]
        found += [r[0] for r in db.execute("PRAGMA integrity_check") if r[0] != "ok"]
        found += [f"broken link in {r[0]}" for r in db.execute("PRAGMA foreign_key_check")]
        return found
    except sql.DatabaseError as e:
        return [str(e)]


def audit_hash(prev_hash, row):
    return hashlib.sha256((prev_hash + json.dumps(row, sort_keys=True, separators=(",", ":"))).encode()).hexdigest()


def audit(db, actor, action, **detail):
    """Adds one entry that is chained to the one before. Give it ids, never the user's words."""
    last = db.execute("SELECT hash FROM audit_log ORDER BY seq DESC LIMIT 1").fetchone()
    prev = last["hash"] if last else "0" * 64
    row = {"at": now(), "actor": actor, "action": action, "detail": json.dumps(detail, sort_keys=True)}
    db.execute("INSERT INTO audit_log (at, actor, action, detail, prev_hash, hash) VALUES (?,?,?,?,?,?)",
               (*row.values(), prev, audit_hash(prev, row)))


def audit_is_intact(db):
    prev = "0" * 64
    for r in db.execute("SELECT * FROM audit_log ORDER BY seq"):
        row = {k: r[k] for k in ("at", "actor", "action", "detail")}
        if r["prev_hash"] != prev or r["hash"] != audit_hash(prev, row):
            return False
        prev = r["hash"]
    return True


class Vault:
    def __init__(self, folder):
        self.folder = Path(folder)
        self.path = self.folder / "jarvis.db"
        self.lock = threading.RLock()
        self.db = self.master = self.clock = None

    @property
    def unlocked(self):
        return self.db is not None

    @contextmanager
    def tx(self):
        """The database, for one transaction: everything inside is saved, or nothing is. Do not nest."""
        with self.lock:
            if self.db is None:
                raise Fault("E_LOCKED", "The memory is locked. Unlock it first.")
            with self.db:
                yield self.db

    def create(self, device_name):
        """First start only: a new master key, an empty database and a token for this device."""
        with self.lock:
            if self.path.exists():
                raise Fault("E_VALIDATION", "A database already exists. Unlock it with your key or recovery code.")
            master = secrets.token_bytes(32)
            half_made = self.path.with_suffix(".new")         # so a crash here never leaves a broken jarvis.db
            for leftover in (half_made, Path(f"{self.path}-wal"), Path(f"{self.path}-shm")):
                leftover.unlink(missing_ok=True)
            db = open_db(half_made, derive(master, "db"))
            db.executescript("BEGIN;" + Path(__file__).with_name("schema.sql").read_text() + "COMMIT;")
            with db:
                db.execute("INSERT INTO schema_migrations VALUES (?, ?)", (SCHEMA_VERSION, now()))
                token = add_device(db, device_name)
                audit(db, "user", "vault.create")
            db.close()
            half_made.rename(self.path)
            self._open(master)
            return master, token

    def unlock(self, master, device_name=None):
        """The key itself is the proof, so its owner may also ask for a token for a new device."""
        with self.lock:
            if not self.path.exists():
                raise Fault("E_NOT_FOUND", "There is no database yet. Create one, or restore a backup.")
            if self.db is None:
                self._open(master)
            elif not secrets.compare_digest(master, self.master):
                raise Fault("E_AUTH", "This key does not open the database.")
            with self.db:
                audit(self.db, "user", "vault.unlock")
                return add_device(self.db, device_name) if device_name else None

    def _open(self, master):
        db, version = open_db(self.path, derive(master, "db")), None
        try:
            healthy = db.execute("PRAGMA quick_check(1)").fetchone()[0] == "ok"
            version = db.execute("SELECT max(version) FROM schema_migrations").fetchone()[0]
            wrong_key = False
        except sql.DatabaseError as e:
            healthy, wrong_key = False, "not a database" in str(e)
        if not healthy or version != SCHEMA_VERSION:
            db.close()
            backups = sorted((self.folder / "backups").glob("jarvis-*.db"))
            hint = f"The last backup is {backups[-1].name}, see scripts/restore.sh." if backups else "There is no backup."
            if wrong_key:                         # a damaged first page looks exactly the same
                raise Fault("E_AUTH", f"This key does not open the database. It belongs to another one, or the file is damaged. {hint}")
            if healthy:
                raise Fault("E_DAMAGED", f"The database has version {version}, this program needs {SCHEMA_VERSION}.")
            raise Fault("E_DAMAGED", f"The database is damaged and was not opened. {hint}")
        db.execute("PRAGMA journal_mode = WAL")
        self.clock = HybridClock(db.execute("SELECT id FROM devices ORDER BY paired_at, id LIMIT 1").fetchone()[0])
        if last := db.execute("SELECT max(hlc) FROM ops").fetchone()[0]:
            self.clock.ms, self.clock.n = int(last[:13]), int(last[14:18], 16)   # never step back after a restart
        self.db, self.master = db, master

    def flush(self):
        """Empties the write-ahead file, which would otherwise keep old text for a while."""
        with self.lock:
            if self.db is not None:
                self.db.execute("PRAGMA wal_checkpoint(TRUNCATE)")

    def close(self):
        """Locks: closes the file and drops the key."""
        with self.lock:
            if self.db is not None:
                with self.db:
                    audit(self.db, "user", "vault.lock")
                self.flush()
                self.db.close()
            self.db = self.master = self.clock = None


def add_device(db, name, tier="laptop"):
    """Returns the token once. Only its hash is stored."""
    token = secrets.token_urlsafe(32)
    device = uuid7()
    db.execute("INSERT INTO devices (id, name, tier, token_hash, paired_at) VALUES (?,?,?,?,?)",
               (device, name, tier, hashlib.sha256(token.encode()).digest(), now()))
    audit(db, "user", "device.add", device=device)
    return token


def device_for(db, token):
    row = db.execute("SELECT id, tier FROM devices WHERE token_hash = ? AND revoked_at IS NULL",
                     (hashlib.sha256((token or "").encode()).digest(),)).fetchone()
    if not row:
        raise Fault("E_AUTH", "Unknown device token.")
    return {"id": row["id"], "tier": row["tier"]}
