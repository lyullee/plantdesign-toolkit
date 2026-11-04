class DesignError(Exception):
    def __init__(self, message, *, code="invalid_input", details=None, status=422):
        super().__init__(message)
        self.code = code
        self.details = details or {}
        self.status = status

    def as_dict(self):
        return {"code": self.code, "message": str(self), "details": self.details}


class NotFound(DesignError):
    def __init__(self, message):
        super().__init__(message, code="not_found", status=404)


class Conflict(DesignError):
    def __init__(self, message):
        super().__init__(message, code="conflict", status=409)
