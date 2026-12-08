-- The SQLite schema, from design/UML/code/E-R.puml. Files (CVs, snapshots, run logs) live under data/
-- and are referenced by path. Times are ISO 8601 text in UTC. Every statement is idempotent: the
-- schema is applied at each start.

CREATE TABLE IF NOT EXISTS setting (
    key TEXT PRIMARY KEY,
    value_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS profile (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    name TEXT, email TEXT, phone TEXT, links TEXT, summary TEXT,
    master_cv_docx TEXT, master_cv_pdf TEXT, cv_paragraphs_json TEXT
);

CREATE TABLE IF NOT EXISTS answer (
    key TEXT PRIMARY KEY,
    question TEXT NOT NULL,
    answer TEXT NOT NULL,
    approved_at TEXT,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS search (
    id INTEGER PRIMARY KEY,
    titles TEXT, keywords TEXT, locations TEXT,
    remote INTEGER NOT NULL DEFAULT 0,
    salary_min INTEGER,
    min_score INTEGER,
    active INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS source (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    label TEXT,
    kind TEXT NOT NULL CHECK (kind IN ('ats', 'api', 'careers')),
    terms_url TEXT, terms_checked_on TEXT, attribution TEXT,
    enabled INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS company (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    website TEXT, careers_url TEXT, ats TEXT, ats_board TEXT,
    watch INTEGER NOT NULL DEFAULT 0,
    suggested_by_agent INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS job (
    id INTEGER PRIMARY KEY,
    source_id INTEGER REFERENCES source(id),
    company_id INTEGER REFERENCES company(id),
    url TEXT NOT NULL,
    title TEXT NOT NULL,
    location TEXT, posted_at TEXT, description_text TEXT, snapshot_dir TEXT,
    fingerprint TEXT NOT NULL UNIQUE,
    first_seen TEXT NOT NULL,
    -- D4 (Database.ADDED adds them to an older database)
    company TEXT, remote INTEGER, prefilter_score REAL, filter_reason TEXT,
    duplicate_of INTEGER REFERENCES job(id),
    snooze_until TEXT,  -- T3
    -- the job's states (stateMachine.puml); the Job class owns the transitions
    state TEXT NOT NULL DEFAULT 'discovered' CHECK (state IN (
        'discovered', 'filtered_out', 'scored', 'archived', 'tailored', 'ready_for_review', 'rejected',
        'snoozed', 'ready_to_fill', 'filling', 'needs_answer', 'filled', 'halted', 'abandoned', 'submitted'))
);

CREATE TABLE IF NOT EXISTS match (
    job_id INTEGER PRIMARY KEY REFERENCES job(id),
    score INTEGER NOT NULL CHECK (score BETWEEN 0 AND 100),
    reasons_json TEXT, gaps_json TEXT, flags_json TEXT,
    run_id INTEGER REFERENCES run(id)
);

CREATE TABLE IF NOT EXISTS tailoring (
    id INTEGER PRIMARY KEY,
    job_id INTEGER NOT NULL REFERENCES job(id),
    cv_docx TEXT, cv_pdf TEXT, letter_docx TEXT, letter_pdf TEXT,
    diff_json TEXT, honesty_flags_json TEXT, fit_json TEXT, note TEXT,
    content_hash TEXT NOT NULL,
    run_id INTEGER REFERENCES run(id),
    created_at TEXT
);

CREATE TABLE IF NOT EXISTS approval (
    id INTEGER PRIMARY KEY,
    job_id INTEGER NOT NULL REFERENCES job(id),
    tailoring_id INTEGER NOT NULL REFERENCES tailoring(id),
    answers_hash TEXT NOT NULL,
    channel TEXT NOT NULL CHECK (channel IN ('app', 'telegram')),
    approved_at TEXT NOT NULL,
    voided_at TEXT,
    content_hash TEXT,  -- T4: the tailoring's Word files when approved
    token TEXT  -- T4: what the fill (A1) must present
);

CREATE TABLE IF NOT EXISTS application (
    id INTEGER PRIMARY KEY,
    job_id INTEGER NOT NULL UNIQUE REFERENCES job(id),
    tailoring_id INTEGER REFERENCES tailoring(id),
    approval_id INTEGER REFERENCES approval(id),
    filled_at TEXT, submitted_at TEXT,
    confirmed_by TEXT CHECK (confirmed_by IN ('user', 'mail')),
    answers_given_json TEXT, record_dir TEXT,
    -- the application's states (stateMachine.puml); the Application class owns the transitions
    state TEXT NOT NULL DEFAULT 'submitted' CHECK (state IN (
        'submitted', 'in_process', 'interview', 'offer', 'accepted', 'declined', 'closed'))
);

CREATE TABLE IF NOT EXISTS event (
    id INTEGER PRIMARY KEY,
    application_id INTEGER NOT NULL REFERENCES application(id),
    at TEXT NOT NULL,
    kind TEXT NOT NULL,
    source TEXT NOT NULL CHECK (source IN ('user', 'mail', 'agent')),
    detail TEXT
);

CREATE TABLE IF NOT EXISTS interview_set (
    id INTEGER PRIMARY KEY,
    application_id INTEGER NOT NULL REFERENCES application(id),
    level TEXT NOT NULL CHECK (level IN ('easy', 'medium', 'hard')),
    brief TEXT, questions_json TEXT
);

CREATE TABLE IF NOT EXISTS practice (
    id INTEGER PRIMARY KEY,
    interview_set_id INTEGER NOT NULL REFERENCES interview_set(id),
    question_no INTEGER NOT NULL,
    answer TEXT, score INTEGER, feedback TEXT,
    at TEXT NOT NULL
);

-- mail: job-related, possibly job-related and set-aside messages only; forgotten ones leave no row
-- (contract 5)
CREATE TABLE IF NOT EXISTS mail_rule (
    id INTEGER PRIMARY KEY,
    kind TEXT NOT NULL CHECK (kind IN ('allow', 'block', 'ats_domain')),
    value TEXT NOT NULL,
    added_by TEXT NOT NULL CHECK (added_by IN ('user', 'register')),
    UNIQUE (kind, value)
);

CREATE TABLE IF NOT EXISTS mail_config (
    version INTEGER PRIMARY KEY,
    thresholds_json TEXT NOT NULL,
    laya_questions_json TEXT NOT NULL,
    judge_instructions_json TEXT NOT NULL,
    rules_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    created_by TEXT NOT NULL CHECK (created_by IN ('teacher', 'user')),
    replay_json TEXT,
    active INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS mail_message (
    message_id TEXT PRIMARY KEY,
    account TEXT NOT NULL, folder TEXT NOT NULL,
    at TEXT NOT NULL,
    sender TEXT, subject TEXT, thread_ids TEXT,
    settled_by TEXT NOT NULL CHECK (settled_by IN ('header_rule', 'fusion', 'judge', 'user')),
    matched_rule INTEGER REFERENCES mail_rule(id),
    laya_probability REAL, laya_kind TEXT, link_similarity REAL,
    judge_verdict TEXT CHECK (judge_verdict IN ('yes', 'no')),
    judge_kind TEXT,
    verdict TEXT NOT NULL CHECK (verdict IN ('certain', 'possibly', 'set_aside')),
    confirmed_by_user INTEGER NOT NULL DEFAULT 0,
    kind TEXT,
    application_id INTEGER REFERENCES application(id),
    deadline TEXT,
    cloud_ai_status TEXT NOT NULL DEFAULT 'local' CHECK (cloud_ai_status IN ('local', 'waiting', 'sent'))
);

CREATE TABLE IF NOT EXISTS mail_decision (
    message_id TEXT PRIMARY KEY REFERENCES mail_message(message_id) ON DELETE CASCADE,
    config_version INTEGER NOT NULL REFERENCES mail_config(version),
    trace_json TEXT NOT NULL,
    sent_text TEXT
);

CREATE TABLE IF NOT EXISTS mail_feedback (
    id INTEGER PRIMARY KEY,
    -- no foreign key: a "not about a job" message is forgotten, its feedback row stays anonymous
    message_id TEXT,
    verdict TEXT NOT NULL CHECK (verdict IN ('like', 'dislike')),
    reason TEXT CHECK (reason IN ('not_job', 'wrong_kind', 'wrong_application', 'wrong_date',
                                  'should_be_certain', 'wrongly_sent')),
    correction_json TEXT,
    at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS mail_example (
    id INTEGER PRIMARY KEY,
    label TEXT NOT NULL CHECK (label IN ('job', 'not_job')),
    kind TEXT,
    application_id INTEGER REFERENCES application(id),
    vector_ref TEXT,
    signals_json TEXT NOT NULL,
    source TEXT NOT NULL CHECK (source IN ('feedback', 'missed', 'test_set'))
);

CREATE TABLE IF NOT EXISTS mail_cursor (
    account_folder TEXT PRIMARY KEY,
    mbox_offset INTEGER NOT NULL,
    -- one-way fingerprint of the last message read (S5): finds the place again after compaction
    anchor TEXT,
    mtime REAL
);

CREATE TABLE IF NOT EXISTS embedding (
    kind TEXT NOT NULL CHECK (kind IN ('job', 'cv', 'answer', 'question', 'mail')),
    ref_id TEXT NOT NULL,
    model TEXT NOT NULL,
    dim INTEGER NOT NULL,
    vector BLOB NOT NULL,
    text_hash TEXT NOT NULL,
    PRIMARY KEY (kind, ref_id)
);

-- the same texts for full-text search, the fallback while Ollama is not running (F7)
CREATE VIRTUAL TABLE IF NOT EXISTS embedding_text USING fts5(
    kind UNINDEXED, ref_id UNINDEXED, text, tokenize = 'unicode61 remove_diacritics 2'
);

CREATE TABLE IF NOT EXISTS decision (
    id INTEGER PRIMARY KEY,
    job_id INTEGER NOT NULL REFERENCES job(id),
    verdict TEXT NOT NULL CHECK (verdict IN ('reject', 'snooze', 'edit')),
    reason TEXT,
    at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS run (
    id INTEGER PRIMARY KEY,
    role TEXT NOT NULL, engine TEXT NOT NULL, model TEXT, effort TEXT,
    trigger TEXT NOT NULL CHECK (trigger IN ('user', 'background')),
    started TEXT NOT NULL, ended TEXT,
    status TEXT NOT NULL CHECK (status IN ('running', 'ok', 'failed', 'stopped', 'timeout', 'cancelled')),
    log_path TEXT NOT NULL,
    job_id INTEGER REFERENCES job(id),
    error TEXT
);

CREATE TABLE IF NOT EXISTS notification (
    id INTEGER PRIMARY KEY,
    channel TEXT NOT NULL CHECK (channel IN ('desktop', 'telegram', 'email')),
    event TEXT NOT NULL,
    ref TEXT,
    sent_at TEXT NOT NULL,
    reply TEXT
);

CREATE TABLE IF NOT EXISTS schedule (
    task TEXT PRIMARY KEY,
    every_minutes INTEGER NOT NULL,
    next_run TEXT, last_run TEXT,
    paused INTEGER NOT NULL DEFAULT 0
);
