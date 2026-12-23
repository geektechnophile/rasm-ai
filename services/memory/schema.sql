-- Conventions: ids are UUIDv7 text. Times are UTC ISO-8601 text. JSON columns are checked with json_valid().
PRAGMA foreign_keys = ON;

-- ---------- devices and sync ----------
CREATE TABLE devices (
  id TEXT PRIMARY KEY, name TEXT NOT NULL,
  tier TEXT NOT NULL CHECK (tier IN ('laptop','phone','watch')),
  token_hash BLOB, paired_at TEXT NOT NULL, last_seen_at TEXT, revoked_at TEXT
);
CREATE TABLE ops (                              -- append-only change log, one row per edit
  rev INTEGER PRIMARY KEY AUTOINCREMENT,        -- laptop revision, used as the pull cursor
  op_id TEXT NOT NULL UNIQUE,
  device_id TEXT NOT NULL REFERENCES devices(id),
  hlc TEXT NOT NULL, entity TEXT NOT NULL, entity_id TEXT NOT NULL,
  fields TEXT NOT NULL CHECK (json_valid(fields)), received_at TEXT NOT NULL
);
CREATE INDEX ops_by_entity ON ops(entity, entity_id);
CREATE TABLE field_clock (                      -- which edit currently wins, per field
  entity TEXT NOT NULL, entity_id TEXT NOT NULL, field TEXT NOT NULL, hlc TEXT NOT NULL,
  PRIMARY KEY (entity, entity_id, field)
) WITHOUT ROWID;
CREATE TABLE blobs (                            -- audio files, encrypted one by one on disk
  sha256 TEXT PRIMARY KEY, path TEXT NOT NULL, nonce BLOB NOT NULL, mime TEXT NOT NULL,
  bytes INTEGER NOT NULL, duration_ms INTEGER, created_at TEXT NOT NULL, delete_after TEXT
);

-- ---------- ideas ----------
CREATE TABLE threads (
  id TEXT PRIMARY KEY, title TEXT NOT NULL, summary TEXT, domain TEXT NOT NULL,
  created_by TEXT NOT NULL, updated_at TEXT NOT NULL, deleted_at TEXT
);
CREATE TABLE thought_seeds (
  id TEXT PRIMARY KEY,
  source_device TEXT NOT NULL CHECK (source_device IN ('laptop','phone','watch')),
  domain TEXT NOT NULL DEFAULT 'mixed' CHECK (domain IN ('personal','professional','mixed')),
  captured_at TEXT NOT NULL, transcript TEXT, audio_sha256 TEXT REFERENCES blobs(sha256),
  energy_state TEXT CHECK (energy_state IS NULL OR json_valid(energy_state)),
  status TEXT NOT NULL DEFAULT 'seed' CHECK (status IN ('seed','active','stalled','shipped','archived')),
  status_changed_at TEXT NOT NULL, last_touched_at TEXT NOT NULL,
  thread_id TEXT REFERENCES threads(id),
  sync_version INTEGER NOT NULL DEFAULT 1, deleted_at TEXT
);
CREATE INDEX seeds_by_touch ON thought_seeds(status, last_touched_at);
CREATE TABLE status_history (                   -- feeds the Idea-to-Action Scoreboard
  seq INTEGER PRIMARY KEY AUTOINCREMENT,
  seed_id TEXT NOT NULL REFERENCES thought_seeds(id), from_status TEXT, to_status TEXT NOT NULL,
  at TEXT NOT NULL, actor TEXT NOT NULL
);
CREATE INDEX status_by_seed ON status_history(seed_id, at);
CREATE TABLE artifacts (                        -- concept notes, diagrams, scripts (never executed), checklists
  id TEXT PRIMARY KEY, seed_id TEXT REFERENCES thought_seeds(id),
  kind TEXT NOT NULL CHECK (kind IN ('concept_note','draft','diagram','script','checklist')),
  title TEXT NOT NULL, body TEXT NOT NULL, created_by TEXT NOT NULL, created_at TEXT NOT NULL
);

-- ---------- principles graph ----------
CREATE TABLE principles (
  id TEXT PRIMARY KEY, kind TEXT NOT NULL CHECK (kind IN ('principle','decision','constraint')),
  domain TEXT NOT NULL, current_version INTEGER NOT NULL, created_at TEXT NOT NULL, retired_at TEXT
);
CREATE TABLE principle_versions (               -- a change adds a version, nothing is overwritten
  principle_id TEXT NOT NULL REFERENCES principles(id), version INTEGER NOT NULL,
  statement TEXT NOT NULL, rationale TEXT, source_message_id TEXT,
  valid_from TEXT NOT NULL, valid_to TEXT, PRIMARY KEY (principle_id, version)
);
CREATE TABLE edges (
  id TEXT PRIMARY KEY, src_type TEXT NOT NULL, src_id TEXT NOT NULL, dst_type TEXT NOT NULL, dst_id TEXT NOT NULL,
  relation TEXT NOT NULL CHECK (relation IN ('relates_to','supports','contradicts','supersedes','derived_from')),
  weight REAL NOT NULL DEFAULT 1.0, reason TEXT, created_by TEXT NOT NULL, created_at TEXT NOT NULL, deleted_at TEXT,
  UNIQUE (src_type, src_id, dst_type, dst_id, relation)
);
CREATE TABLE contradictions (
  id TEXT PRIMARY KEY, subject_type TEXT NOT NULL, subject_id TEXT NOT NULL,
  principle_id TEXT NOT NULL, principle_version INTEGER NOT NULL,
  quote_new TEXT NOT NULL, quote_old TEXT NOT NULL, confidence REAL NOT NULL,
  state TEXT NOT NULL DEFAULT 'open' CHECK (state IN ('open','kept','updated','exception','dismissed')),
  created_at TEXT NOT NULL, resolved_at TEXT,
  UNIQUE (subject_type, subject_id, principle_id, principle_version),
  FOREIGN KEY (principle_id, principle_version) REFERENCES principle_versions(principle_id, version)
);

-- ---------- progress engine ----------
CREATE TABLE goals (
  id TEXT PRIMARY KEY, title TEXT NOT NULL,
  domain TEXT NOT NULL CHECK (domain IN ('personal','professional')),
  area TEXT, cadence_days INTEGER NOT NULL DEFAULT 7, target_date TEXT,
  status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active','stalled','done','dropped')),
  created_at TEXT NOT NULL, deleted_at TEXT,
  sync_version INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE progress_events (
  id TEXT PRIMARY KEY, goal_id TEXT REFERENCES goals(id), seed_id TEXT REFERENCES thought_seeds(id),
  domain TEXT NOT NULL CHECK (domain IN ('personal','professional')),
  kind TEXT NOT NULL CHECK (kind IN ('win','blocker','open_loop','habit')),
  text TEXT NOT NULL, quote TEXT NOT NULL, message_id TEXT, confidence REAL NOT NULL,
  confirmed INTEGER NOT NULL DEFAULT 0 CHECK (confirmed IN (0,1)), resolved_at TEXT, created_at TEXT NOT NULL
);
CREATE INDEX progress_by_goal ON progress_events(goal_id, created_at);
CREATE TABLE energy_samples (                    -- your own normal, for the energy score (11.2)
  id TEXT PRIMARY KEY, at TEXT NOT NULL,
  wpm REAL NOT NULL, pause_share REAL NOT NULL, pitch_sd REAL NOT NULL
);
CREATE INDEX energy_by_time ON energy_samples(at);

CREATE TABLE domain_conflicts (
  id TEXT PRIMARY KEY, rule TEXT NOT NULL, personal_goal_id TEXT REFERENCES goals(id),
  professional_goal_id TEXT REFERENCES goals(id), evidence TEXT NOT NULL CHECK (json_valid(evidence)),
  created_at TEXT NOT NULL, resolved_at TEXT
);

-- ---------- conversation ----------
CREATE TABLE sessions (
  id TEXT PRIMARY KEY, device TEXT NOT NULL, started_at TEXT NOT NULL, ended_at TEXT, summary TEXT
);
CREATE TABLE messages (
  id TEXT PRIMARY KEY, session_id TEXT NOT NULL REFERENCES sessions(id),
  role TEXT NOT NULL CHECK (role IN ('user','assistant')), persona TEXT, text TEXT NOT NULL,
  energy_state TEXT, created_at TEXT NOT NULL
);
CREATE VIRTUAL TABLE search_fts USING fts5(entity UNINDEXED, entity_id UNINDEXED, body, tokenize='porter unicode61');
INSERT INTO search_fts(search_fts, rank) VALUES ('secure-delete', 1);   -- without this, forgotten words stay in the index
CREATE TABLE vector_points (                    -- what is in Qdrant, so it can be rebuilt
  point_id TEXT PRIMARY KEY, collection TEXT NOT NULL CHECK (collection IN ('ideas','principles','sessions')),
  entity TEXT NOT NULL, entity_id TEXT NOT NULL, chunk INTEGER NOT NULL DEFAULT 0,
  embed_model TEXT NOT NULL, content_hash TEXT NOT NULL
);

-- ---------- autonomous agent ----------
CREATE TABLE jobs (
  id TEXT PRIMARY KEY, kind TEXT NOT NULL, idem_key TEXT NOT NULL UNIQUE,
  priority INTEGER NOT NULL CHECK (priority BETWEEN 0 AND 3), budget TEXT NOT NULL,
  payload TEXT NOT NULL CHECK (json_valid(payload)), origin TEXT NOT NULL,
  depth INTEGER NOT NULL DEFAULT 0 CHECK (depth <= 1),            -- stops self-triggering chains
  state TEXT NOT NULL DEFAULT 'queued'
    CHECK (state IN ('queued','running','paused','done','failed','dead')),
  attempts INTEGER NOT NULL DEFAULT 0 CHECK (attempts <= 3),      -- no endless retries
  not_before TEXT, lease_until TEXT, last_error TEXT, created_at TEXT NOT NULL
);
CREATE INDEX jobs_queue ON jobs(state, priority, not_before);
CREATE TABLE runs (
  id TEXT PRIMARY KEY, job_id TEXT NOT NULL REFERENCES jobs(id), goal TEXT NOT NULL,
  steps INTEGER NOT NULL DEFAULT 0, tokens INTEGER NOT NULL DEFAULT 0,
  stop_reason TEXT, started_at TEXT NOT NULL, ended_at TEXT
);
CREATE TABLE tool_calls (
  idem_key TEXT PRIMARY KEY,                    -- run_id:step:tool, so a replay never writes twice
  run_id TEXT NOT NULL REFERENCES runs(id), step INTEGER NOT NULL, tool TEXT NOT NULL,
  args TEXT NOT NULL CHECK (json_valid(args)), result TEXT, state TEXT NOT NULL, undo TEXT, at TEXT NOT NULL
);
CREATE TABLE schedules (
  id TEXT PRIMARY KEY, due_at TEXT NOT NULL, job_kind TEXT NOT NULL, payload TEXT NOT NULL,
  reason TEXT NOT NULL, created_by TEXT NOT NULL, fired_at TEXT, cancelled_at TEXT
);
CREATE TABLE proposals (                        -- anything the agent may not do alone
  id TEXT PRIMARY KEY, run_id TEXT REFERENCES runs(id),
  action TEXT NOT NULL CHECK (action IN ('archive','merge','revive','add_principle','edit_principle','add_goal','edit_goal','delete')),
  target_type TEXT NOT NULL, target_id TEXT, patch TEXT NOT NULL CHECK (json_valid(patch)), reason TEXT NOT NULL,
  state TEXT NOT NULL DEFAULT 'pending' CHECK (state IN ('pending','approved','rejected','expired')),
  created_at TEXT NOT NULL, expires_at TEXT NOT NULL, decided_at TEXT, decided_on TEXT
);
CREATE TABLE nudges (
  id TEXT PRIMARY KEY, kind TEXT NOT NULL, text TEXT NOT NULL, device TEXT NOT NULL, haptic TEXT NOT NULL DEFAULT 'none',
  state TEXT NOT NULL DEFAULT 'queued' CHECK (state IN ('queued','shown','acted','dismissed','suppressed')),
  created_at TEXT NOT NULL, shown_at TEXT
);
CREATE TABLE briefings (
  day TEXT PRIMARY KEY, text TEXT NOT NULL, audio_sha256 TEXT REFERENCES blobs(sha256), audio_ms INTEGER,
  source_ids TEXT NOT NULL CHECK (json_valid(source_ids)), quality TEXT NOT NULL CHECK (quality IN ('basic','full')),
  created_at TEXT NOT NULL
);
CREATE TABLE debate_packs (
  id TEXT PRIMARY KEY, thread_id TEXT NOT NULL REFERENCES threads(id),
  questions TEXT NOT NULL CHECK (json_valid(questions)), created_at TEXT NOT NULL, expires_at TEXT NOT NULL
);

-- ---------- audit and settings ----------
CREATE TABLE audit_log (
  seq INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT NOT NULL, actor TEXT NOT NULL, action TEXT NOT NULL,
  detail TEXT NOT NULL CHECK (json_valid(detail)), prev_hash TEXT NOT NULL, hash TEXT NOT NULL UNIQUE
);
CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT NOT NULL, updated_at TEXT NOT NULL);
CREATE TABLE schema_migrations (version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL);

CREATE TRIGGER ops_no_update BEFORE UPDATE ON ops        -- only change allowed: blanking for "forget this"
WHEN NEW.fields <> '{}' OR NEW.rev <> OLD.rev OR NEW.op_id <> OLD.op_id OR NEW.hlc <> OLD.hlc
  OR NEW.device_id <> OLD.device_id OR NEW.entity <> OLD.entity OR NEW.entity_id <> OLD.entity_id
BEGIN SELECT RAISE(ABORT, 'ops is append-only'); END;
CREATE TRIGGER ops_no_delete BEFORE DELETE ON ops BEGIN SELECT RAISE(ABORT, 'ops is append-only'); END;
CREATE TRIGGER audit_no_update BEFORE UPDATE ON audit_log BEGIN SELECT RAISE(ABORT, 'audit_log is append-only'); END;
CREATE TRIGGER audit_no_delete BEFORE DELETE ON audit_log BEGIN SELECT RAISE(ABORT, 'audit_log is append-only'); END;
CREATE TRIGGER seed_status_log AFTER UPDATE OF status ON thought_seeds WHEN OLD.status <> NEW.status BEGIN
  INSERT INTO status_history (seed_id, from_status, to_status, at, actor)
  VALUES (NEW.id, OLD.status, NEW.status, NEW.status_changed_at, 'system');
END;

-- ---------- views used by the dashboard and the Dream Cycle ----------
CREATE VIEW v_stale_ideas AS                    -- 30-day Idea Half-Life
  SELECT id, transcript, status, last_touched_at,
         CAST(julianday('now') - julianday(last_touched_at) AS INTEGER) AS idle_days
  FROM thought_seeds
  WHERE status IN ('seed','active','stalled') AND deleted_at IS NULL
    AND julianday('now') - julianday(last_touched_at) > 30;
CREATE VIEW v_scoreboard AS                     -- how far each captured idea has ever got
  SELECT s.domain, COUNT(*) AS captured,
         SUM(s.status IN ('active','stalled','shipped') OR EXISTS
             (SELECT 1 FROM status_history h WHERE h.seed_id = s.id AND h.to_status IN ('active','shipped'))) AS became_active,
         SUM(s.status = 'shipped' OR EXISTS
             (SELECT 1 FROM status_history h WHERE h.seed_id = s.id AND h.to_status = 'shipped')) AS shipped
  FROM thought_seeds s WHERE s.deleted_at IS NULL GROUP BY s.domain;
CREATE VIEW v_goal_health AS                    -- stalled = no progress for twice the goal's own rhythm
  SELECT g.id, g.title, g.domain, g.cadence_days, MAX(p.created_at) AS last_progress_at,
         SUM(p.kind = 'win' AND julianday('now') - julianday(p.created_at) <= 7) AS wins_7d,
         julianday('now') - julianday(COALESCE(MAX(CASE WHEN p.kind IN ('win','habit') THEN p.created_at END), g.created_at))
           > 2 * g.cadence_days AS is_stalled
  FROM goals g LEFT JOIN progress_events p ON p.goal_id = g.id
  WHERE g.status = 'active' AND g.deleted_at IS NULL GROUP BY g.id;
