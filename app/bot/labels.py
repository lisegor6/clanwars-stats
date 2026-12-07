"""Human-readable labels only; never used for persistence or decisions."""

from datetime import datetime
from zoneinfo import ZoneInfo

LABELS = {
    "preparation": "🟡 Подготовка",
    "inWar": "⚔️ Идёт война",
    "warEnded": "🏁 Завершена",
    "ended": "🏁 Сезон завершён",
    "unknown": "неизвестно",
    "COMPLETE": "✅ Полные",
    "PARTIAL": "⚠️ Неполные",
    "UNKNOWN": "❔ Неизвестно",
    "OK": "✅ В норме",
    "ERROR": "🔴 Ошибка",
    "DEGRADED": "🟡 Есть ограничения",
    "READY": "✅ Готов",
    "SENT": "✅ Доставлено",
    "NOT_SENT": "ещё не отправлено",
    "PENDING": "в очереди",
    "SENDING": "отправляется",
    "BLOCKED": "заблокировано",
    "FAILED": "ошибка",
    "FAILED_RETRYABLE": "ожидает повторной отправки",
    "DEAD": "доставка невозможна",
    "CANCELLED": "отменено",
    "EXPIRED": "срок истёк",
    "PARTIALLY_SENT": "доставлено части получателей",
    "MISSING": "файл отсутствует",
    "CORRUPT": "файл повреждён",
    "NOT_CREATED": "отчёт ещё не создан",
    "NOT_ANNOUNCED": "день ещё не объявлен",
    "DISCOVERY_PENDING": "ищем войну",
    "PREPARATION": "подготовка",
    "INWAR": "идёт война",
    "ENDED_WAITING_REPORT": "война завершена, готовится отчёт",
    "REPORT_READY": "✅ Отчёт готов",
    "REPORT_FAILED": "ошибка создания отчёта",
    "REPORT_UNVERIFIED_SOURCE": "источник отчёта не подтверждён",
    "UNVERIFIED_SOURCE": "источник не подтверждён",
    "FINAL_PARTIAL": "итог неполный",
    "OWN_FINAL_PARTIAL": "итог неполный",
    "API_RETRYABLE_ERROR": "API недоступен, будет повтор",
    "DISCOVERY_UNCERTAINTY": "война пока не подтверждена",
    "OWN_PENDING": "ожидается опрос",
    "OWN_ACTIVE": "война отслеживается",
    "OWN_ENDED": "ожидается уточнение итога",
    "OWN_COMPLETE": "итог подтверждён",
    "FOREIGN": "война другого клана",
    "PLACEHOLDER": "день ещё не объявлен",
    "LEGACY_UNVERIFIED": "исторический источник не подтверждён",
}


def state_label(value: str) -> str:
    return " / ".join(LABELS.get(part.strip(), part.strip()) for part in value.split("/"))


def date_text(value: datetime | None, timezone: str = "Europe/Minsk") -> str:
    return (
        value.astimezone(ZoneInfo(timezone)).strftime("%d.%m.%Y · %H:%M")
        if value
        else "ещё не было"
    )
