from __future__ import annotations

import base64
import hashlib
import hmac
import re
from dataclasses import dataclass


class PersonalAccessDenied(Exception):
    """Generic denial: deliberately contains no owner/tag/token information."""


@dataclass(frozen=True)
class PrivateActor:
    user_id: int
    chat_id: int
    private: bool
    bot: bool = False
    forwarded: bool = False

    def require(self) -> None:
        if (
            type(self.user_id) is not int
            or type(self.chat_id) is not int
            or any(type(flag) is not bool for flag in (self.private, self.bot, self.forwarded))
            or not 0 < self.user_id < 2**63
            or self.chat_id != self.user_id
            or not self.private
            or self.bot
            or self.forwarded
        ):
            raise PersonalAccessDenied("Личный раздел доступен только владельцу в ЛС.")


@dataclass(frozen=True)
class OwnedAccount:
    link_id: int
    account_id: int
    player_tag: str
    generation: str


class PersonalCallbacks:
    """Short signed callbacks; still require an active DB ownership check at use."""

    VERSION = "vp1"
    ACTIONS = frozenset(
        {"view", "cost", "time", "hist", "hall", "rerender", "unlink", "import", "remove"}
    )
    VILLAGES = frozenset({"h", "b"})

    @classmethod
    def valid_action(cls, action: str) -> bool:
        return (
            action in cls.ACTIONS
            or action in {"tz", "tz0", "tz1", "tz2"}
            or action == "settings"
            or action in {"rates", "rsave", "rcancel", "rback"}
            or bool(re.fullmatch(r"u[hb][0-5][ct](?:00|10|15|20)?", action))
            or bool(re.fullmatch(r"e[0-9]{1,3}", action))
            or bool(re.fullmatch(r"[dw][0-9]{1,4}", action))
            or bool(re.fullmatch(r"g[0-9]{1,3}", action))
            or bool(re.fullmatch(r"j[0-9]{1,3}", action))
            or bool(re.fullmatch(r"c[0-9]{3}p[0-9]{4}", action))
            or bool(re.fullmatch(r"m[0-9]{8}", action))
            or bool(re.fullmatch(r"s[0-9]{1,3}", action))
            or bool(re.fullmatch(r"[xk][0-9]{1,12}", action))
            or action in {"params", "psave", "pzone", "pcancel"}
            or bool(re.fullmatch(r"p[hb][0-9]{1,2}", action))
            or bool(re.fullmatch(r"p[HB][0-9]{1,1}", action))
            or bool(re.fullmatch(r"pz[0-9]{1,1}", action))
            or action == "api"
            or bool(re.fullmatch(r"a[0-9]{1,3}", action))
        )

    def __init__(self, key: bytes) -> None:
        if len(key) < 32:
            raise ValueError("Callback key must have at least 256 bits")
        self._key = key

    def _signature(self, actor: PrivateActor, account: OwnedAccount, body: str) -> str:
        raw = f"{actor.user_id}:{account.account_id}:{account.generation}:{body}".encode()
        return (
            base64.urlsafe_b64encode(hmac.new(self._key, raw, hashlib.sha256).digest()[:12])
            .decode()
            .rstrip("=")
        )

    def issue(
        self, actor: PrivateActor, account: OwnedAccount, village: str, action: str, now: int
    ) -> str:
        actor.require()
        if village not in self.VILLAGES or not self.valid_action(action) or not 0 <= now < 2**40:
            raise ValueError("Invalid callback scope")
        body = f"{self.VERSION}:{account.link_id}:{village}:{action}:{now + 600}"
        result = f"{body}:{self._signature(actor, account, body)}"
        if len(result.encode()) > 64:
            raise ValueError("Callback exceeds Telegram limit")
        return result

    def check(
        self, actor: PrivateActor, account: OwnedAccount, data: str, now: int
    ) -> tuple[str, str]:
        actor.require()
        try:
            if len(data.encode()) > 64:
                raise ValueError
            version, link, village, action, expiry, signature = data.split(":")
            body = data.rsplit(":", 1)[0]
            valid = (
                version == self.VERSION
                and int(link) == account.link_id
                and village in self.VILLAGES
                and self.valid_action(action)
                and now < int(expiry) <= now + 600
                and hmac.compare_digest(signature, self._signature(actor, account, body))
            )
            if not valid:
                raise ValueError
        except (ValueError, UnicodeError):
            raise PersonalAccessDenied("Кнопка устарела. Откройте личное меню.") from None
        return village, action
