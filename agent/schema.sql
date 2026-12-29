CREATE TABLE IF NOT EXISTS companies (
    id          BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    key         TEXT NOT NULL UNIQUE,
    name        TEXT NOT NULL,
    website     TEXT NOT NULL DEFAULT '',
    status      TEXT NOT NULL DEFAULT 'new',
    attempts    INT  NOT NULL DEFAULT 0,
    last_error  TEXT NOT NULL DEFAULT '',
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS signals (
    company_id   BIGINT NOT NULL REFERENCES companies(id) ON DELETE CASCADE,
    kind         TEXT NOT NULL,
    position     INT  NOT NULL,
    status       TEXT NOT NULL,
    url          TEXT NOT NULL DEFAULT '',
    text         TEXT NOT NULL DEFAULT '',
    error        TEXT NOT NULL DEFAULT '',
    links        JSONB NOT NULL DEFAULT '[]',
    collected_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (company_id, kind)
);
CREATE TABLE IF NOT EXISTS verdicts (
    company_id       BIGINT PRIMARY KEY REFERENCES companies(id) ON DELETE CASCADE,
    fit              TEXT NOT NULL,
    confidence       DOUBLE PRECISION NOT NULL,
    confidence_parts JSONB NOT NULL,
    reasoning        TEXT NOT NULL,
    evidence         JSONB NOT NULL,
    question         TEXT NOT NULL,
    adjustments      JSONB NOT NULL,
    model            TEXT NOT NULL,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS runs (
    id          BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    trigger     TEXT NOT NULL,
    status      TEXT NOT NULL DEFAULT 'running',
    started_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    finished_at TIMESTAMPTZ,
    processed   INT NOT NULL DEFAULT 0,
    failed      INT NOT NULL DEFAULT 0,
    note        TEXT NOT NULL DEFAULT ''
);
-- The database itself refuses a second run while one is active.
CREATE UNIQUE INDEX IF NOT EXISTS one_active_run ON runs (status) WHERE status = 'running';
-- One row: remembers when "Run now" was last used, to limit how often it works.
CREATE TABLE IF NOT EXISTS run_button (
    id           INT PRIMARY KEY,
    last_used_at TIMESTAMPTZ NOT NULL
);
INSERT INTO run_button VALUES (1, 'epoch') ON CONFLICT DO NOTHING;
