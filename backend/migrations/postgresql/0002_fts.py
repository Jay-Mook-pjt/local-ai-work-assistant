"""PostgreSQL twin of 0002: the word index for meeting and document chunks.

SQLite uses an FTS5 virtual table. Here it is a plain table with a GIN index on to_tsvector('simple', terms):
`terms` already holds the app's pre-processed words (Korean particles stripped + Hangul bigrams), so the
'simple' configuration (lower-case, no stemming, no stop words) indexes exactly those words, like unicode61."""

from sqlalchemy import text

VERSION = 2


def upgrade(conn) -> None:
    conn.execute(text(
        "CREATE TABLE IF NOT EXISTS chunks_fts (terms TEXT NOT NULL, chunk_id VARCHAR(32) NOT NULL, project_id VARCHAR(32), "
        "source_kind VARCHAR(20) NOT NULL)"))
    conn.execute(text("CREATE INDEX IF NOT EXISTS ix_chunks_fts_terms ON chunks_fts USING GIN (to_tsvector('simple', terms))"))
    conn.execute(text("CREATE INDEX IF NOT EXISTS ix_chunks_fts_chunk ON chunks_fts (chunk_id)"))
    conn.execute(text("CREATE INDEX IF NOT EXISTS ix_chunks_fts_scope ON chunks_fts (project_id, source_kind)"))
