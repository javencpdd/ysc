"""Transport-independent application errors. Detail must be suitable for operators."""


class Problem(Exception):
    def __init__(self, code: str, detail: str, status: int = 400):
        super().__init__(detail)
        self.code = code
        self.status = status
        self.detail = detail

    def as_dict(self):
        return {"code": self.code, "detail": self.detail, "status": self.status}


def require(condition, code: str, detail: str, status: int = 400):
    if not condition:
        raise Problem(code, detail, status)
