"""Daily backup, its check, the restore into an empty folder, and the second copy."""
import subprocess, sys
from datetime import date, timedelta

import pytest

from common.errors import Fault
from conftest import ROOT
from memory import backup, store
from memory.vault import Vault, to_recovery_code

KEEP = {"backups_daily": 7, "backups_weekly": 4}


@pytest.fixture
def filled(vault):
    with vault.tx() as db:
        for n in range(200):
            store.add_idea(db, vault.clock, vault.me, f"Idea {n} " + "about something " * 10)
        store.save_principle(db, vault.clock, vault.me, "Test your backups.")
    return vault


def program(*args, key=""):
    return subprocess.run([sys.executable, "-m", "memory.backup", *map(str, args)], input=key, cwd=ROOT / "services",
                          capture_output=True, text=True)


def test_backup_restores_into_an_empty_folder(filled, tmp_path):
    made = backup.make(filled, KEEP)
    assert made["rows"]["thought_seeds"] == 200
    with filled.tx() as db:
        store.add_idea(db, filled.clock, filled.me, "Written after the backup")
    file, target = filled.folder / "backups" / made["file"], tmp_path / "restored"
    target.mkdir()
    r = program("restore", file, target, key=to_recovery_code(filled.key))       # exactly what scripts/restore.sh runs
    assert r.returncode == 0 and r.stdout.startswith("OK  integrity check passed"), r.stderr
    copy = Vault(target)
    copy.unlock(filled.key)
    with copy.tx() as db:
        assert db.execute("SELECT count(*) FROM thought_seeds").fetchone()[0] == 200
        store.add_idea(db, copy.clock, filled.me, "The restored memory works")
    copy.close()


def test_restore_never_touches_an_existing_memory(filled, tmp_path):
    file = filled.folder / "backups" / backup.make(filled, KEEP)["file"]
    r = program("restore", file, filled.folder, key=filled.key.hex())
    assert r.returncode == 1 and "is not empty" in r.stderr
    r = program("restore", file, tmp_path / "x", key="00" * 32)
    assert r.returncode == 1 and "this key does not open it" in r.stderr and not (tmp_path / "x").exists()
    r = program("restore", tmp_path / "missing.db", tmp_path / "x", key=filled.key.hex())
    assert r.returncode == 1 and "There is no file" in r.stderr and not (tmp_path / "missing.db").exists()


@pytest.mark.parametrize("damage", ["cut", "flip"])
def test_a_damaged_backup_is_noticed(filled, tmp_path, damage):
    file = filled.folder / "backups" / backup.make(filled, KEEP)["file"]
    raw = bytearray(file.read_bytes())
    if damage == "cut":
        raw = raw[:-3 * 4096]
    else:
        raw[len(raw) // 2] ^= 1
    file.write_bytes(raw)
    r = program("restore", file, tmp_path / "x", key=filled.key.hex())
    assert r.returncode == 1 and "FAILED" in r.stderr
    assert not (tmp_path / "x/jarvis.db").exists()


def test_a_failed_check_keeps_the_older_backup(filled, monkeypatch):
    file = filled.folder / "backups" / backup.make(filled, KEEP)["file"]
    before = file.read_bytes()
    monkeypatch.setattr(backup, "check", lambda *_: (_ for _ in ()).throw(Fault("E_DAMAGED", "broken")))
    with pytest.raises(Fault):
        backup.make(filled, KEEP)
    assert file.read_bytes() == before


def test_keeps_seven_days_and_four_weeks(tmp_path):
    today = date(2026, 12, 22)
    for n in range(60):
        (tmp_path / f"jarvis-{today - timedelta(n)}.db").touch()
    (tmp_path / "jarvis-notes.txt").touch()
    backup.clean_up(tmp_path, 7, 4)
    left = sorted(f.name[7:17] for f in tmp_path.glob("jarvis-*.db"))
    assert left == ["2026-12-06", "2026-12-13", "2026-12-16", "2026-12-17", "2026-12-18", "2026-12-19", "2026-12-20",
                    "2026-12-21", "2026-12-22"]                      # two Sundays, plus the last seven days
    assert (tmp_path / "jarvis-notes.txt").exists()


def test_second_copy_is_equal_and_survives_a_new_install(tmp_path):
    here, there = tmp_path / "here", tmp_path / "there"
    here.mkdir(), there.mkdir()
    (here / "jarvis-2026-12-22.db").write_bytes(b"new")
    (there / "jarvis-2026-12-21.db").write_bytes(b"old")
    r = program("copy", here, there)
    assert "jarvis-2026-12-22.db" in r.stdout, r.stderr
    assert (there / "jarvis-2026-12-22.db").read_bytes() == b"new" and (there / "jarvis-2026-12-21.db").exists()
    assert backup.copy(here, there, KEEP) == []
    (here / "jarvis-2026-12-22.db").unlink()                         # an empty folder after a new install
    backup.copy(here, there, KEEP)
    assert len(list(there.iterdir())) == 2
