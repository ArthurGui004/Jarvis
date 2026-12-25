"""Google Calendar OAuth and read-only events adapter using the standard library."""

import asyncio
import json
import os
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from jarvis.providers.calendar_base import CalendarAuthorizationRequired, CalendarIntegrationError, CalendarProvider

CALENDAR_READONLY_SCOPE = "https://www.googleapis.com/auth/calendar.readonly"
AUTHORIZATION_ENDPOINT = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_ENDPOINT = "https://oauth2.googleapis.com/token"
EVENTS_ENDPOINT = "https://www.googleapis.com/calendar/v3/calendars/primary/events"


class GoogleCalendarProvider:
    """OAuth code flow plus the Calendar events.list GET operation only."""

    def __init__(self, data_dir: Path, client_id: str | None = None, client_secret: str | None = None):
        self.data_dir = data_dir
        self.token_path = data_dir / "google_calendar_token.json"
        self.credentials_path = data_dir / "google_calendar_client.json"
        stored = self._read_credentials()
        self.client_id = client_id or os.getenv("GOOGLE_CALENDAR_CLIENT_ID", "").strip() or str(stored.get("client_id", ""))
        self.client_secret = client_secret or os.getenv("GOOGLE_CALENDAR_CLIENT_SECRET", "").strip() or str(stored.get("client_secret", ""))

    def _read_credentials(self) -> dict[str, object]:
        try:
            value = json.loads(self.credentials_path.read_text(encoding="utf-8"))
        except (OSError, ValueError, json.JSONDecodeError):
            return {}
        return value if isinstance(value, dict) else {}

    def save_client_credentials(self, client_id: str, client_secret: str) -> None:
        client_id = client_id.strip()
        client_secret = client_secret.strip()
        if not client_id or not client_secret:
            raise ValueError("Informe o Client ID e o Client Secret.")
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.credentials_path.write_text(
            json.dumps({"client_id": client_id, "client_secret": client_secret}) + chr(10),
            encoding="utf-8",
        )
        try:
            self.credentials_path.chmod(0o600)
        except OSError:
            pass
        self.client_id = client_id
        self.client_secret = client_secret

    def authorization_url(self, redirect_uri: str, state: str) -> str:
        self._require_client_credentials()
        query = urlencode({
            "client_id": self.client_id,
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "scope": CALENDAR_READONLY_SCOPE,
            "access_type": "offline",
            "prompt": "consent",
            "state": state,
        })
        return f"{AUTHORIZATION_ENDPOINT}?{query}"

    async def exchange_code(self, code: str, redirect_uri: str) -> None:
        self._require_client_credentials()
        data = await asyncio.to_thread(self._post_form, TOKEN_ENDPOINT, {
            "code": code,
            "client_id": self.client_id,
            "client_secret": self.client_secret,
            "redirect_uri": redirect_uri,
            "grant_type": "authorization_code",
        })
        if not data.get("access_token"):
            raise CalendarIntegrationError("O Google não retornou um token de acesso.")
        if "refresh_token" not in data:
            existing = self._read_token()
            if existing.get("refresh_token"):
                data["refresh_token"] = existing["refresh_token"]
        self._save_token(data)

    async def list_events(self, time_min: str, time_max: str) -> list[dict[str, object]]:
        token = self._read_token()
        if not token.get("access_token"):
            raise CalendarAuthorizationRequired("Conecte o Google Agenda para consultar eventos.")
        if float(token.get("expires_at", 0)) <= time.time() + 30:
            token = await self._refresh_token(token)

        events: list[dict[str, object]] = []
        page_token = ""
        while True:
            params = {
                "timeMin": time_min,
                "timeMax": time_max,
                "singleEvents": "true",
                "orderBy": "startTime",
                "maxResults": "2500",
            }
            if page_token:
                params["pageToken"] = page_token
            request = Request(
                f"{EVENTS_ENDPOINT}?{urlencode(params)}",
                headers={"Authorization": f"Bearer {token['access_token']}"},
                method="GET",
            )
            result = await asyncio.to_thread(self._request_json, request)
            events.extend(item for item in result.get("items", []) if isinstance(item, dict))
            page_token = str(result.get("nextPageToken", ""))
            if not page_token:
                return events

    async def _refresh_token(self, token: dict[str, object]) -> dict[str, object]:
        refresh = token.get("refresh_token")
        if not refresh:
            raise CalendarAuthorizationRequired("A autorização expirou. Conecte o Google Agenda novamente.")
        self._require_client_credentials()
        fresh = await asyncio.to_thread(self._post_form, TOKEN_ENDPOINT, {
            "client_id": self.client_id,
            "client_secret": self.client_secret,
            "refresh_token": refresh,
            "grant_type": "refresh_token",
        })
        fresh["refresh_token"] = refresh
        self._save_token(fresh)
        return fresh

    def _require_client_credentials(self) -> None:
        if not self.client_id or not self.client_secret:
            raise CalendarAuthorizationRequired(
                "Configure GOOGLE_CALENDAR_CLIENT_ID e GOOGLE_CALENDAR_CLIENT_SECRET no arquivo .env."
            )

    def _read_token(self) -> dict[str, object]:
        try:
            token = json.loads(self.token_path.read_text(encoding="utf-8"))
        except (OSError, ValueError, json.JSONDecodeError):
            return {}
        return token if isinstance(token, dict) else {}

    def _save_token(self, token: dict[str, object]) -> None:
        token["expires_at"] = time.time() + int(token.get("expires_in", 3600))
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.token_path.write_text(json.dumps(token) + "\n", encoding="utf-8")
        try:
            self.token_path.chmod(0o600)
        except OSError:
            pass

    @staticmethod
    def _post_form(url: str, data: dict[str, object]) -> dict[str, object]:
        request = Request(url, data=urlencode(data).encode(), headers={"Content-Type": "application/x-www-form-urlencoded"}, method="POST")
        return GoogleCalendarProvider._request_json(request)

    @staticmethod
    def _request_json(request: Request) -> dict[str, object]:
        try:
            with urlopen(request, timeout=15) as response:
                data = json.loads(response.read().decode("utf-8"))
        except HTTPError as exc:
            raise CalendarIntegrationError(f"O Google Agenda retornou HTTP {exc.code}.") from exc
        except (URLError, TimeoutError, OSError) as exc:
            raise CalendarIntegrationError("Não foi possível alcançar o Google Agenda.") from exc
        except (ValueError, UnicodeDecodeError) as exc:
            raise CalendarIntegrationError("O Google Agenda retornou uma resposta inválida.") from exc
        if not isinstance(data, dict):
            raise CalendarIntegrationError("O Google Agenda retornou uma resposta inválida.")
        return data
