CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS pgcrypto;

-- ─────────────────────────────────────────────────────────────────────────
CREATE TABLE creator (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    channel_id      TEXT NOT NULL UNIQUE,
    channel_url     TEXT NOT NULL,
    display_name    TEXT,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- ─────────────────────────────────────────────────────────────────────────
CREATE TABLE creator_source (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    creator_id          UUID NOT NULL REFERENCES creator(id) ON DELETE CASCADE,
    scope_description   TEXT NOT NULL,
    scope_version       INT NOT NULL DEFAULT 1,
    status              TEXT NOT NULL DEFAULT 'created'
                         CHECK (status IN ('created','discovering','processing','ready','failed')),
    created_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_refreshed_at   TIMESTAMPTZ
);

-- one active source per creator for MVP: simplifies deletion (cascade from creator is safe)
-- and matches the PRD's out-of-scope note on multi-creator/multi-source collections.
CREATE UNIQUE INDEX idx_one_source_per_creator ON creator_source(creator_id);

-- ─────────────────────────────────────────────────────────────────────────
CREATE TABLE video (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    creator_id          UUID NOT NULL REFERENCES creator(id) ON DELETE CASCADE,
    youtube_video_id    TEXT NOT NULL,
    title               TEXT,
    url                 TEXT NOT NULL,
    published_at        TIMESTAMPTZ,
    duration_seconds    INT,
    language            TEXT,
    discovered_at       TIMESTAMPTZ NOT NULL DEFAULT now(),

    ingestion_status    TEXT NOT NULL DEFAULT 'discovered'
                         CHECK (ingestion_status IN (
                             'discovered',
                             'captions_found',
                             'transcribing',
                             'transcribed',
                             'chunking',
                             'embedding',
                             'indexed',
                             'missing_transcript',
                             'failed'
                         )),
    ingestion_error     TEXT,
    ingestion_attempts  INT NOT NULL DEFAULT 0,
    last_ingested_at    TIMESTAMPTZ,

    UNIQUE (creator_id, youtube_video_id)
);
CREATE INDEX idx_video_creator_status ON video(creator_id, ingestion_status);
CREATE INDEX idx_video_published_at ON video(published_at DESC);

-- ─────────────────────────────────────────────────────────────────────────
CREATE TABLE transcript (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    video_id            UUID NOT NULL REFERENCES video(id) ON DELETE CASCADE,
    source_type         TEXT NOT NULL CHECK (source_type IN ('caption','whisper')),
    language            TEXT,
    raw_segments        JSONB NOT NULL,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (video_id)
);

-- ─────────────────────────────────────────────────────────────────────────
CREATE TABLE passage (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    video_id            UUID NOT NULL REFERENCES video(id) ON DELETE CASCADE,
    transcript_id       UUID NOT NULL REFERENCES transcript(id) ON DELETE CASCADE,
    chunk_index         INT NOT NULL,
    text                TEXT NOT NULL,
    start_seconds       NUMERIC NOT NULL,
    end_seconds         NUMERIC NOT NULL,
    token_count         INT,
    embedding           vector(384) NOT NULL,

    video_youtube_id    TEXT NOT NULL,
    video_url           TEXT NOT NULL,
    video_title         TEXT,
    published_at        TIMESTAMPTZ,
    language            TEXT,

    created_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (video_id, chunk_index)
);
CREATE INDEX idx_passage_embedding ON passage USING hnsw (embedding vector_cosine_ops);
CREATE INDEX idx_passage_video ON passage(video_id);
CREATE INDEX idx_passage_published_at ON passage(published_at DESC);

-- ─────────────────────────────────────────────────────────────────────────
CREATE TABLE ingestion_job (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    source_id           UUID NOT NULL REFERENCES creator_source(id) ON DELETE CASCADE,
    job_type            TEXT NOT NULL CHECK (job_type IN ('initial_ingest','refresh')),
    status              TEXT NOT NULL DEFAULT 'queued'
                         CHECK (status IN ('queued','running','completed','completed_with_errors','failed')),
    total_videos        INT NOT NULL DEFAULT 0,
    processed_videos    INT NOT NULL DEFAULT 0,
    failed_videos       INT NOT NULL DEFAULT 0,
    started_at          TIMESTAMPTZ,
    finished_at         TIMESTAMPTZ,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
    error_summary       TEXT
);
CREATE INDEX idx_job_status ON ingestion_job(status);

CREATE TABLE ingestion_job_video (
    job_id              UUID NOT NULL REFERENCES ingestion_job(id) ON DELETE CASCADE,
    video_id            UUID NOT NULL REFERENCES video(id) ON DELETE CASCADE,
    status              TEXT NOT NULL DEFAULT 'pending'
                         CHECK (status IN ('pending','running','done','failed')),
    attempts            INT NOT NULL DEFAULT 0,
    last_error          TEXT,
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (job_id, video_id)
);
