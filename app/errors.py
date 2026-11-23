"""여러 계층이 함께 쓰는 예외."""


class Conflict(ValueError):
    """다른 실행·다른 탭과 겹쳐 지금은 할 수 없는 요청 (API 에서 HTTP 409)."""
