"""SI platform modules (SI-C …): project organisation, traceability, portfolio. Design: docs/SI-B-design.md."""


class SIError(Exception):
    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.status_code = status_code
