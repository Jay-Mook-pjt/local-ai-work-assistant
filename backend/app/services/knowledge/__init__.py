"""Knowledge base (PHASE F): uploaded work documents → text → chunks → full-text search.

    extract.py  file → Blocks (text + where it came from: page / slide / sheet / section)
    chunk.py    Blocks → chunks of a few paragraphs, never crossing a page / slide / sheet
    index.py    upload validation, storage, the `document_index` background job, delete / move
    search.py   project-scoped Korean full-text search (FTS5 candidates → BM25 re-rank)

Files are only read: no macros, formulas, links or embedded objects are executed or followed.
"""

FILE_TYPES = ("pdf", "docx", "xlsx", "pptx", "txt", "md")
TEXT_STATUSES = ("PENDING", "EXTRACTED", "NO_TEXT", "FAILED")


class KnowledgeError(Exception):
    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.status_code = status_code
