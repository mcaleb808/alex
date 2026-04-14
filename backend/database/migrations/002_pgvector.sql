-- Pgvector support for Alex (GCP Cloud SQL Postgres 16)
-- Replaces the S3 Vectors bucket used in the AWS deployment.
-- Only applied on Cloud SQL — the AWS Aurora path still uses S3 Vectors.

CREATE EXTENSION IF NOT EXISTS vector;

-- Generic vector store — mirrors the AWS S3Vectors namespace/id/metadata shape.
-- Embedding width is 1536 to match OpenAI text-embedding-3-small, which replaces
-- SageMaker all-MiniLM-L6-v2 on the GCP path.
CREATE TABLE IF NOT EXISTS vectors (
    id            VARCHAR(255) NOT NULL,
    namespace     VARCHAR(64)  NOT NULL,
    embedding     vector(1536) NOT NULL,
    metadata      JSONB DEFAULT '{}',
    created_at    TIMESTAMP    DEFAULT NOW(),
    PRIMARY KEY (namespace, id)
);

-- Approximate NN index (ivfflat) — fine for tens of thousands of rows.
-- Would switch to hnsw for > 1M rows.
CREATE INDEX IF NOT EXISTS idx_vectors_embedding
    ON vectors USING ivfflat (embedding vector_cosine_ops) WITH (lists = 100);

CREATE INDEX IF NOT EXISTS idx_vectors_namespace ON vectors (namespace);
