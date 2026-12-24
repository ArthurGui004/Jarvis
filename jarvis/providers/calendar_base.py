"""Provider-neutral contract for read-only calendar integrations."""

from typing import Protocol


class CalendarIntegrationError(RuntimeError):
    """A calendar integration problem that can be shown safely in the UI."""


class CalendarAuthorizationRequired(CalendarIntegrationError):
    """OAuth setup or authorization must be completed before reading events."""


class CalendarProvider(Protocol):
    def authorization_url(self, redirect_uri: str, state: str) -> str: ...
    async def exchange_code(self, code: str, redirect_uri: str) -> None: ...
    async def list_events(self, time_min: str, time_max: str) -> list[dict[str, object]]: ...
