"""Encrypted backups: one a day, checked right after it is written.

Also a small program for the scripts:
  python -m memory.backup restore <file> <empty folder>      key or recovery code on standard input
  python -m memory.backup copy <folder> <other folder>       needs no key, because the files stay encrypted
"""
import filecmp, logging, os, shutil, sys, time
from datetime import date
from pathlib import Path

from common.errors import Fault
from memory.vault import audit, audit_is_intact, derive, from_recovery_code, open_db, problems

log = logging.getLogger("jarvis")
COUNTED = ("thought_seeds", "principles", "messages", "ops", "audit_log")


def check(path, master):
    """Opens a database file and proves it is complete. Returns the number of rows, or raises."""
    if not Path(path).is_file():                            # opening a missing file would create an empty one
        raise Fault("E_NOT_FOUND", f"There is no file {path}")
    db = open_db(path, derive(master, "db"))
    try:
        found = problems(db)
        if not found and not audit_is_intact(db):
            found = ["the audit log was changed"]
        if found:
            wrong_key = found == ["file is not a database"]
            raise Fault("E_AUTH" if wrong_key else "E_DAMAGED",
                        f"{Path(path).name}: " + ("this key does not open it" if wrong_key else "; ".join(found[:3])))
        return {t: db.execute(f"SELECT count(*) FROM {t}").fetchone()[0] for t in COUNTED}
    finally:
        db.close()


def make(vault, keep):
    """Writes today's backup, checks it, then removes old ones. A second call on the same day replaces the first."""
    folder = vault.folder / "backups"
    folder.mkdir(exist_ok=True)
    target = folder / f"jarvis-{date.today().isoformat()}.db"
    draft = target.with_suffix(".part")
    draft.unlink(missing_ok=True)
    with vault.tx() as db:
        audit(db, "system", "backup.make", file=target.name)
        master = vault.master
    source = open_db(vault.path, derive(master, "db"))      # its own connection, so chatting goes on meanwhile
    try:
        source.execute("VACUUM INTO ?", (str(draft),))
    finally:
        source.close()
    counts = check(draft, master)                           # a failed check leaves yesterday's backup untouched
    with open(draft, "rb") as f:
        os.fsync(f.fileno())
    draft.replace(target)
    return {"file": target.name, "bytes": target.stat().st_size, "rows": counts, "removed": clean_up(folder, keep["backups_daily"], keep["backups_weekly"])}


def clean_up(folder, daily, weekly):
    """Keeps the newest `daily` backups, plus the newest one of each of the last `weekly` weeks."""
    files = sorted(folder.glob("jarvis-????-??-??.db"), reverse=True)
    keep, weeks = set(files[:daily]), {}
    for f in files:
        weeks.setdefault(date.fromisoformat(f.stem[7:]).isocalendar()[:2], f)
    keep |= set(list(weeks.values())[:weekly])
    for f in (old := [f for f in files if f not in keep]):
        f.unlink()
    return [f.name for f in old]


def restore(backup, folder, master):
    """Copies a backup into an EMPTY folder as jarvis.db and checks the copy."""
    folder = Path(folder)
    if folder.exists() and any(folder.iterdir()):
        raise Fault("E_VALIDATION", f"{folder} is not empty. Nothing was changed.")
    check(backup, master)
    folder.mkdir(parents=True, exist_ok=True)
    draft = folder / "jarvis.part"
    shutil.copyfile(backup, draft)
    counts = check(draft, master)
    with open(draft, "rb") as f:
        os.fsync(f.fileno())
    draft.rename(folder / "jarvis.db")
    return counts


def copy(folder, other, keep):
    """Second copy on another drive, compared byte by byte. The other drive is tidied by its own content only, so
    an empty data/backups/ after a new install can never empty it."""
    done = []
    for f in sorted(Path(folder).glob("jarvis-????-??-??.db")):
        target = Path(other) / f.name
        if target.exists() and filecmp.cmp(f, target, shallow=False):
            continue
        draft = target.with_suffix(".part")
        shutil.copyfile(f, draft)
        with open(draft, "rb") as copied:
            os.fsync(copied.fileno())
        if not filecmp.cmp(f, draft, shallow=False):
            draft.unlink()
            raise Fault("E_DAMAGED", f"{f.name}: the copy on the second drive differs. Check that drive.")
        draft.replace(target)
        done.append(f.name)
    clean_up(Path(other), keep["backups_daily"], keep["backups_weekly"])
    return done


def run_daily(vault, keep, stopping):
    """Looks once a minute, so the first unlock of a day gives that day's backup. Waits longer after a failure."""
    while not stopping.wait(60):
        today = vault.folder / "backups" / f"jarvis-{date.today().isoformat()}.db"
        if vault.unlocked and not today.exists():
            try:
                log.info("backup: %s done", make(vault, keep)["file"])
            except Exception as e:
                log.error("backup FAILED: %s", e if isinstance(e, Fault) else type(e).__name__)
                stopping.wait(540)


if __name__ == "__main__":
    started = time.monotonic()
    try:
        action, source, target = sys.argv[1:]
        if action == "copy":
            from common.config import config
            print(f"Second copy: {', '.join(copy(source, target, config()['retention'])) or 'up to date'}")
        else:
            secret = sys.stdin.readline().strip()
            rows = restore(source, target, bytes.fromhex(secret) if len(secret) == 64 else from_recovery_code(secret))
            print(f"OK  integrity check passed in {time.monotonic() - started:.1f} s. " + ", ".join(f"{k}: {v}" for k, v in rows.items()))
    except Fault as e:
        sys.exit(f"FAILED  {e.message}")
