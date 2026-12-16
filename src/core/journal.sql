-- The journal (ARCHITECTURE.md §5.5): what the outside world was told, and what it answered.
-- Each connection must run PRAGMA foreign_keys = ON, or SQLite ignores every REFERENCES below.

CREATE TABLE answers(
  task_id TEXT NOT NULL,
  about TEXT NOT NULL,             -- About.key
  answer_id TEXT NOT NULL,
  text TEXT NOT NULL,              -- after the secret cut
  PRIMARY KEY (task_id, about)
) STRICT;

CREATE TABLE sealed_drafts(
  sealed_id TEXT PRIMARY KEY,
  task_id TEXT NOT NULL,
  draft_attempt INTEGER NOT NULL CHECK (draft_attempt >= 1),
  material TEXT NOT NULL,
  write_extras TEXT NOT NULL,
  material_hash TEXT NOT NULL CHECK (length(material_hash) = 64),
  UNIQUE (task_id, draft_attempt),
  UNIQUE (task_id, sealed_id),
  UNIQUE (sealed_id, material_hash)
) STRICT;

-- The service must have confirmed the very hash that was sealed.
CREATE TABLE confirmations(
  sealed_id TEXT PRIMARY KEY,
  confirmation_id TEXT NOT NULL UNIQUE,
  service_hash TEXT NOT NULL,
  FOREIGN KEY (sealed_id, service_hash) REFERENCES sealed_drafts(sealed_id, material_hash)
) STRICT;

-- The employee said yes, and the service hashed something else. The yes is kept, and the submit is refused.
CREATE TABLE hash_mismatches(
  sealed_id TEXT NOT NULL,
  confirmation_id TEXT PRIMARY KEY,
  sealed_hash TEXT NOT NULL,
  service_hash TEXT NOT NULL,
  CHECK (sealed_hash <> service_hash),
  FOREIGN KEY (sealed_id, sealed_hash) REFERENCES sealed_drafts(sealed_id, material_hash)
) STRICT;

CREATE TABLE declines(
  sealed_id TEXT PRIMARY KEY REFERENCES sealed_drafts(sealed_id),
  reading TEXT NOT NULL,
  fields TEXT NOT NULL             -- a JSON list. The employee's comment is not kept.
) STRICT;

-- One per task, written before the POST.
CREATE TABLE write_intents(
  task_id TEXT PRIMARY KEY,
  sealed_id TEXT NOT NULL REFERENCES confirmations(sealed_id),
  started TEXT NOT NULL,
  before TEXT NOT NULL,            -- the listing that a lookup compares with
  FOREIGN KEY (task_id, sealed_id) REFERENCES sealed_drafts(task_id, sealed_id)
) STRICT;

CREATE TABLE receipts(
  task_id TEXT PRIMARY KEY REFERENCES write_intents(task_id),
  record_id TEXT NOT NULL,
  state TEXT NOT NULL,
  recovered INTEGER NOT NULL CHECK (recovered IN (0, 1))
) STRICT;

CREATE TABLE task_attempts(
  task_id TEXT NOT NULL,
  attempt INTEGER NOT NULL CHECK (attempt >= 1),
  starts INTEGER NOT NULL CHECK (starts >= 0),
  last_error_kind TEXT,
  PRIMARY KEY (task_id, attempt)
) STRICT;

CREATE TABLE outcomes(
  task_id TEXT PRIMARY KEY,
  outcome_json TEXT NOT NULL,
  final INTEGER NOT NULL CHECK (final IN (0, 1)),
  retryable INTEGER NOT NULL CHECK (retryable IN (0, 1)),
  CHECK (NOT (final = 1 AND retryable = 1))
) STRICT;

CREATE TABLE lease(
  slot INTEGER PRIMARY KEY CHECK (slot = 1),   -- so there is never a second row
  run_id TEXT NOT NULL,
  holder TEXT NOT NULL,
  heartbeat TEXT NOT NULL,
  expires TEXT NOT NULL
) STRICT;

CREATE TABLE runs(
  run_id TEXT PRIMARY KEY,
  started TEXT NOT NULL,
  last_finished TEXT
) STRICT;

CREATE TRIGGER sealed_drafts_keep BEFORE UPDATE ON sealed_drafts
BEGIN SELECT RAISE(ABORT, 'a sealed draft is never changed'); END;
CREATE TRIGGER sealed_drafts_stay BEFORE DELETE ON sealed_drafts
BEGIN SELECT RAISE(ABORT, 'a sealed draft is never removed'); END;
CREATE TRIGGER confirmations_keep BEFORE UPDATE ON confirmations
BEGIN SELECT RAISE(ABORT, 'a confirmation is never changed'); END;
CREATE TRIGGER confirmations_stay BEFORE DELETE ON confirmations
BEGIN SELECT RAISE(ABORT, 'a confirmation is never removed'); END;
CREATE TRIGGER hash_mismatches_keep BEFORE UPDATE ON hash_mismatches
BEGIN SELECT RAISE(ABORT, 'a hash mismatch is never changed'); END;
CREATE TRIGGER hash_mismatches_stay BEFORE DELETE ON hash_mismatches
BEGIN SELECT RAISE(ABORT, 'a hash mismatch is never removed'); END;

-- One mismatch stops every write of its task, also for a later draft.
CREATE TRIGGER write_intents_need_no_mismatch BEFORE INSERT ON write_intents
WHEN EXISTS (SELECT 1 FROM hash_mismatches JOIN sealed_drafts USING (sealed_id) WHERE task_id = NEW.task_id)
BEGIN SELECT RAISE(ABORT, 'the task has a hash mismatch'); END;
