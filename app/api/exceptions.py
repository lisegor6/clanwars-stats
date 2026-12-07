class ClashApiError(RuntimeError):
    """Base error for a non-successful Clash API operation."""


class ClashApiNotFound(ClashApiError):
    pass


class ClashApiUnavailable(ClashApiError):
    def __init__(self, message: str, retry_after: float = 60) -> None:
        super().__init__(message)
        self.retry_after = retry_after


class ClashApiUnauthorized(ClashApiError):
    pass


class ClashApiMalformed(ClashApiError):
    pass


class ClashApiPermanent(ClashApiError):
    pass
