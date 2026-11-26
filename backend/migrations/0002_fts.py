"""Full-text index for meeting and document chunks (PHASE F uses it).

Korean is pre-processed in the app (particles stripped + Hangul bigrams, the same as
app.services.history_search), so the default unicode61 tokenizer is enough — the
PHASE B experiment showed trigram fails on 2-character words and plain unicode61
misses words with particles. `terms` holds the pre-processed text."""

VERSION = 2
NAME = "chunks_fts (FTS5)"


def upgrade(conn) -> None:
    conn.exec_driver_sql(
        "CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts USING fts5("
        "terms, chunk_id UNINDEXED, project_id UNINDEXED, source_kind UNINDEXED, tokenize='unicode61')"
    )
