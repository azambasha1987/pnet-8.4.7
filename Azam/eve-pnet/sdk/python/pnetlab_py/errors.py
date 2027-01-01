from __future__ import annotations


class PNetLabError(RuntimeError):
    def __init__(self, message: str, status: int = 0, code: str = "", request_id: str = "") -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.request_id = request_id


class AuthenticationError(PNetLabError):
    pass


class ScopeDeniedError(PNetLabError):
    pass


class RateLimitError(PNetLabError):
    def __init__(self, message: str, retry_after: int = 1, request_id: str = "") -> None:
        super().__init__(message, status=429, code="rate_limited", request_id=request_id)
        self.retry_after = retry_after


class ETagMismatchError(PNetLabError):
    pass
