"""Workflows (PHASE J, MODULE 10): named chains of independent steps with retry, history and
approval gates. Definitions are code (definitions.py); executions and step runs are stored.

Step kinds
    AUTO      runs code once (e.g. create a report draft)
    WAIT      waits for another job (meeting analysis, report draft) — checked by the worker
    APPROVAL  stops until a person approves or rejects; anything that changes state outside the
              workflow (finalising a report) happens only in the approve handler
    USER      a person does something in another screen (sending mail through its own preview and
              approval); the step completes when that happened, or the person skips it

The workflow never sends mail, deletes data, or changes a record's status on its own.
"""


class WorkflowError(Exception):
    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.status_code = status_code
