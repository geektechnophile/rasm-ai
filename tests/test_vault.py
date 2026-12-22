"""Keys, encryption, the edit log, the audit log and "forget this"."""
import random

import pytest
import sqlcipher3.dbapi2 as sql
from cryptography.hazmat.primitives.ciphers import Cipher
from cryptography.hazmat.primitives.ciphers.algorithms import AES
from cryptography.hazmat.primitives.ciphers.modes import CBC

from common.errors import Fault
from common.merge import HybridClock
from memory import store
from memory.vault import (Vault, audit, audit_is_intact, derive, device_for, from_recovery_code, open_db, problems,
                          to_recovery_code)


def pages(path, key):
    """Decrypts the raw file without SQLCipher, so that leftovers in unused space become visible too."""
    raw, out = path.read_bytes(), b""
    for at in range(0, len(raw), 4096):
        page = raw[at:at + 4096]
        cipher = Cipher(AES(key), CBC(page[4016:4032])).decryptor()
        out += cipher.update(page[16 if at == 0 else 0:4016]) + cipher.finalize()
    return out


def test_file_is_encrypted_and_only_its_key_opens_it(vault):
    with vault.tx() as db:
        store.add_idea(db, vault.clock, vault.me, "A bakery called Zanzibarquux")
    vault.flush()
    raw = vault.path.read_bytes()
    assert b"SQLite format 3" not in raw and b"anzibarquux" not in raw
    vault.close()
    assert vault.master is None and not vault.unlocked
    with pytest.raises(Fault, match="E_LOCKED"), vault.tx():
        pass
    with pytest.raises(Fault, match="E_AUTH"):
        vault.unlock(bytes(32))
    vault.unlock(vault.key)
    with vault.tx() as db:
        assert db.execute("SELECT transcript FROM thought_seeds").fetchone()[0].endswith("Zanzibarquux")


def test_every_use_has_its_own_key(vault):
    assert len({vault.key, derive(vault.key, "db"), derive(vault.key, "audio"), derive(vault.key, "agent")}) == 4


def test_recovery_code_forgives_look_alikes_and_catches_mistakes(vault):
    code = to_recovery_code(vault.key)
    assert from_recovery_code(code) == vault.key
    assert from_recovery_code(code.lower().replace("-", " ").replace("0", "o").replace("1", "l")) == vault.key
    at = 10 if code[10] != "7" else 11
    for wrong in (code[:at] + ("7" if code[at] != "7" else "8") + code[at + 1:], code[:-1], "", "hello", code + "0"):
        with pytest.raises(Fault, match="typing mistake"):
            from_recovery_code(wrong)


def test_new_device_token_needs_the_key(vault):
    token = vault.unlock(vault.key, "phone")
    with vault.tx() as db:
        assert device_for(db, token)["id"] != vault.me["id"]
        for bad in ("", None, "guess", token[:-1]):
            with pytest.raises(Fault, match="E_AUTH"):
                device_for(db, bad)
        db.execute("UPDATE devices SET revoked_at = 'now' WHERE id = ?", (device_for(db, token)["id"],))
        with pytest.raises(Fault, match="E_AUTH"):
            device_for(db, token)
    with pytest.raises(Fault, match="E_AUTH"):
        vault.unlock(bytes(32), "thief")


def test_an_existing_database_is_never_overwritten(vault):
    with pytest.raises(Fault, match="already exists"):
        vault.create("laptop")


@pytest.mark.parametrize("damage", ["cut short", "one flipped bit", "zeroed page"])
def test_damaged_database_is_not_opened(vault, damage):
    with vault.tx() as db:
        for n in range(400):
            store.add_idea(db, vault.clock, vault.me, f"Idea number {n} " + "with some words " * 20)
    (vault.folder / "backups").mkdir()
    (vault.folder / "backups/jarvis-2026-12-20.db").touch()
    vault.close()
    raw = bytearray(vault.path.read_bytes())
    if damage == "cut short":
        raw = raw[:len(raw) // 2]
    else:                                         # a page of the table itself: the first one after the schema
        size = 4096 if damage == "zeroed page" else 1
        raw[5 * 4096:5 * 4096 + size] = bytes(b ^ 1 if size == 1 else 0 for b in raw[5 * 4096:5 * 4096 + size])
    vault.path.write_bytes(raw)
    with pytest.raises(Fault, match="damaged.*jarvis-2026-12-20.db"):
        vault.unlock(vault.key)
    db = open_db(vault.path, derive(vault.key, "db"))
    assert problems(db)
    db.close()


def test_audit_log_is_chained_and_append_only(vault):
    with vault.tx() as db:
        for n in range(5):
            audit(db, "agent", "tool.call", n=n)
        assert audit_is_intact(db)
    for query in ("UPDATE audit_log SET actor = 'user'", "DELETE FROM audit_log", "DELETE FROM ops"):
        with pytest.raises(sql.DatabaseError, match="append-only"), vault.tx() as db:
            store.add_idea(db, vault.clock, vault.me, "one row, so that there is something to delete")
            db.execute(query)
    with vault.tx() as db:                        # someone with the key removes the trigger and edits one entry
        db.execute("DROP TRIGGER audit_no_update")
        db.execute("UPDATE audit_log SET detail = '{\"n\": 9}' WHERE seq = 4")
        assert not audit_is_intact(db)


def test_edits_are_logged_and_the_newest_wins_in_any_order(vault):
    """1,000 random edits from three devices, delivered in a different order and partly twice, end up the same."""
    rng = random.Random(7)
    clocks = [HybridClock(d, lambda: 1_700_000_000_000 + rng.randrange(50)) for d in ("laptop", "phone", "watch")]
    start = {"source_device": "phone", "domain": "mixed", "captured_at": "t", "transcript": "start", "status": "seed",
             "status_changed_at": "t", "last_touched_at": "t"}
    ops = [{"entity": "thought_seeds", "entity_id": f"idea-{n}", "hlc": clocks[0].tick(), "fields": start} for n in range(20)]
    for n in range(1000):
        fields = {f: v for f, v in {"transcript": f"words {n}", "domain": rng.choice(["personal", "professional"]),
                                    "last_touched_at": f"time {n}"}.items() if rng.random() < 0.6}
        ops.append({"entity": "thought_seeds", "entity_id": f"idea-{rng.randrange(20)}", "hlc": rng.choice(clocks).tick(),
                    "fields": fields or {"domain": "mixed"}})
    results = []
    for _ in range(3):
        first, later = ops[:20], ops[20:] + rng.sample(ops[20:], 200)
        rng.shuffle(later)
        with vault.tx() as db:
            for table in ("field_clock", "thought_seeds"):
                db.execute(f"DELETE FROM {table}")
            for op in first + later:
                store.save_edit(db, op)
            results.append([tuple(r) for r in db.execute(
                "SELECT id, transcript, domain, last_touched_at FROM thought_seeds ORDER BY id")])
    assert len(results[0]) == 20 and results[0] == results[1] == results[2]


def test_clock_never_steps_back(vault):
    clock = HybridClock("a", lambda: 1000)
    first = clock.tick()
    clock.now_ms = lambda: 500                    # Windows corrected the time
    assert clock.tick() > first
    clock.observe(f"{2000:013d}-0000-b")
    assert clock.tick() > f"{2000:013d}-0000-b"
    with pytest.raises(ValueError, match="E_CLOCK_SKEW"):
        clock.observe(f"{10_000_000:013d}-0000-b")
    with vault.tx() as db:
        store.add_idea(db, vault.clock, vault.me, "x")
    before = vault.clock.tick()
    vault.close()
    vault.unlock(vault.key)
    assert vault.clock.tick() > before[:13]


def test_only_known_fields_can_be_edited(vault):
    with vault.tx() as db:
        record = store.add_idea(db, vault.clock, vault.me, "x")
        for fields in ({"id": "y"}, {"transcript = '' --": 1}, {"sync_version": 9}):
            with pytest.raises(Fault, match="cannot be edited"):
                store.save_edit(db, {"entity": "thought_seeds", "entity_id": record, "hlc": "z", "fields": fields})
        with pytest.raises(Fault, match="cannot be edited"):
            store.save_edit(db, {"entity": "devices", "entity_id": record, "hlc": "z", "fields": {"tier": "laptop"}})


def test_principles_keep_every_version(vault):
    with vault.tx() as db:
        record, v1 = store.save_principle(db, vault.clock, vault.me, "Keep it simple.")
        _, v2 = store.save_principle(db, vault.clock, vault.me, "Keep it simple, but tested.", record_id=record)
        rows = db.execute("SELECT version, statement, valid_to IS NULL AS now FROM principle_versions ORDER BY version").fetchall()
        assert [tuple(r) for r in rows] == [(v1, "Keep it simple.", 0), (v2, "Keep it simple, but tested.", 1)]
        assert store.live_text(db, "principles", record) == "Keep it simple, but tested."
        store.retire_principle(db, vault.clock, vault.me, record)
        assert store.live_text(db, "principles", record) is None


def test_forgotten_words_are_gone_from_the_file_itself(vault):
    word = b"zanzibarquux"
    with vault.tx() as db:
        idea = store.add_idea(db, vault.clock, vault.me, f"Call the bakery {word.decode()}")
        for n in range(30):
            store.edit_idea(db, vault.clock, vault.me, idea, {"transcript": f"Version {n} of {word.decode()} " + "bread " * n * 9})
        session, _ = store.add_message(db, "user", f"I talked about {word.decode()}2")
        store.add_idea(db, vault.clock, vault.me, "This one stays: kilimanjaroquux")
    vault.flush()
    assert word in pages(vault.path, derive(vault.key, "db"))       # the check itself works
    with vault.tx() as db:
        store.forget_idea(db, vault.clock, vault.me, idea)
        store.forget_conversation(db, session)
    vault.flush()
    left = pages(vault.path, derive(vault.key, "db")).lower()
    assert word not in left and b"kilimanjaroquux" in left
    assert not (wal := vault.path.with_name("jarvis.db-wal")).exists() or wal.stat().st_size == 0
    with vault.tx() as db:                        # and an edit that arrives late does not bring it back
        store.save_edit(db, {"entity": "thought_seeds", "entity_id": idea, "hlc": "9999999999999-0000-phone",
                             "fields": {"transcript": "back again", "deleted_at": None}})
        assert store.live_text(db, "thought_seeds", idea) is None
        assert problems(db) == []


def test_status_history_feeds_the_scoreboard(vault):
    with vault.tx() as db:
        idea = store.add_idea(db, vault.clock, vault.me, "ship it", "professional")
        store.edit_idea(db, vault.clock, vault.me, idea, {"status": "active"})
        store.edit_idea(db, vault.clock, vault.me, idea, {"status": "shipped"})
        assert tuple(db.execute("SELECT * FROM v_scoreboard").fetchone()) == ("professional", 1, 1, 1)
