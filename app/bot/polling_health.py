import time
from typing import Any

from aiogram.client.session.middlewares.base import BaseRequestMiddleware
from aiogram.methods import GetUpdates


class PollingHealth(BaseRequestMiddleware):
    """Only a successful getUpdates refreshes polling liveness, not getMe."""

    def __init__(self) -> None:
        self.last_success: float | None = None

    async def __call__(self, make_request: Any, bot: Any, method: Any) -> Any:
        result = await make_request(bot, method)
        if isinstance(method, GetUpdates):
            self.last_success = time.monotonic()
        return result

    def alive(self) -> bool:
        return self.last_success is not None and time.monotonic() - self.last_success < 60
