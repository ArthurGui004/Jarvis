"""Seven-day calendar query and deterministic importance classification."""

from datetime import datetime, timedelta, timezone

from jarvis.providers.calendar_base import CalendarProvider

IMPORTANT_COLOR_IDS = {"10", "11"}  # Google event palette: green=10, red=11.
FIXED_KEYWORDS = ("prova", "prazo", "demolay", "de molay")


class CalendarService:
    def __init__(self, provider: CalendarProvider, keyword_loader):
        self.provider = provider
        self.keyword_loader = keyword_loader

    async def upcoming_events(self) -> dict[str, object]:
        start = datetime.now(timezone.utc).replace(microsecond=0)
        end = start + timedelta(days=7)
        raw_events = await self.provider.list_events(_rfc3339(start), _rfc3339(end))
        important = []
        secondary = []
        keywords = tuple(word.casefold() for word in self.keyword_loader() if word.strip())
        for event in raw_events:
            item = _normalize_event(event)
            title_and_description = f"{item['summary']} {item['description']}".casefold()
            reasons = []
            if any(keyword in title_and_description for keyword in FIXED_KEYWORDS):
                reasons.append("regra fixa")
            if str(item.get("color_id", "")) in IMPORTANT_COLOR_IDS:
                reasons.append("evento vermelho ou verde")
            if any(keyword in title_and_description for keyword in keywords):
                reasons.append("palavra-chave personalizada")
            item["importance_reasons"] = reasons
            (important if reasons else secondary).append(item)
        return {"important": important, "secondary": secondary, "window_start": _rfc3339(start), "window_end": _rfc3339(end)}


def _normalize_event(event: dict[str, object]) -> dict[str, object]:
    start = event.get("start")
    if not isinstance(start, dict):
        start = {}
    return {
        "id": str(event.get("id", "")),
        "summary": str(event.get("summary") or "Evento sem título"),
        "description": str(event.get("description") or ""),
        "start": str(start.get("dateTime") or start.get("date") or ""),
        "color_id": str(event.get("colorId", "")),
    }


def _rfc3339(value: datetime) -> str:
    return value.isoformat(timespec="seconds").replace("+00:00", "Z")
