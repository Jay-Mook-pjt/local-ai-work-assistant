"""Reports (PHASE H, MODULE 08).

    kinds.py     report types: sections, scope rules, default period
    data.py      the records [S#] and the exact tables (straight from the DB) for one report
    generate.py  AI draft (narrative only, cited, verified) → a new version; `report_generate` job
    service.py   create / edit (= new version) / restore / finalize / reopen / delete
    export.py    DOCX (python-docx) and PDF (reportlab + NanumGothic)
"""


class ReportError(Exception):
    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.status_code = status_code
