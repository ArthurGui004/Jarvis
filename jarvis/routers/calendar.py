"""Authenticated read-only Google Calendar endpoints."""

import secrets

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse

from jarvis.providers.calendar_base import CalendarIntegrationError
from jarvis.diagnostics import log_error

router = APIRouter(prefix="/api/calendar", tags=["calendar"])


def _service(request: Request):
    return request.app.state.calendar_service


@router.get("/oauth/start", name="calendar_oauth_start")
async def oauth_start(request: Request):
    state = secrets.token_urlsafe(32)
    request.session["calendar_oauth_state"] = state
    redirect_uri = str(request.url_for("calendar_oauth_callback"))
    try:
        location = request.app.state.calendar_provider.authorization_url(redirect_uri, state)
    except CalendarIntegrationError as exc:
        log_error(request.app.state.logger, "Google Calendar OAuth start", exc)
        request.session["calendar_error"] = "A conexão com o Google Agenda está indisponível. Verifique a configuração e tente novamente."
        return RedirectResponse("/", status_code=303)
    return RedirectResponse(location, status_code=302)


@router.get("/oauth/callback", name="calendar_oauth_callback")
async def oauth_callback(request: Request, code: str = "", state: str = "", error: str = ""):
    expected_state = request.session.pop("calendar_oauth_state", None)
    if error:
        request.session["calendar_error"] = "A conexão com o Google Agenda foi cancelada."
        return RedirectResponse("/", status_code=303)
    if not isinstance(expected_state, str) or not expected_state or not state or not secrets.compare_digest(expected_state.encode("utf-8"), state.encode("utf-8")):
        raise HTTPException(status_code=403, detail="Estado OAuth inválido.")
    if not code:
        request.session["calendar_error"] = "O Google não retornou o código de autorização."
        return RedirectResponse("/", status_code=303)
    redirect_uri = str(request.url_for("calendar_oauth_callback"))
    try:
        await request.app.state.calendar_provider.exchange_code(code, redirect_uri)
        request.session.pop("calendar_error", None)
    except CalendarIntegrationError as exc:
        log_error(request.app.state.logger, "Google Calendar OAuth callback", exc)
        request.session["calendar_error"] = "Não foi possível concluir a conexão com o Google Agenda. Tente novamente."
    return RedirectResponse("/", status_code=303)


@router.get("/events")
async def get_events(request: Request):
    try:
        return await _service(request).upcoming_events()
    except CalendarIntegrationError as exc:
        log_error(request.app.state.logger, "Google Calendar events", exc)
        return JSONResponse({"detail": "Google Agenda indisponível. Verifique a conexão ou autorização e tente novamente.", "retry": True}, status_code=503)
    except Exception as exc:
        log_error(request.app.state.logger, "Google Calendar events", exc)
        return JSONResponse({"detail": "Não foi possível carregar os eventos da agenda.", "retry": True}, status_code=503)


@router.post("/refresh")
async def refresh_events(request: Request):
    return await get_events(request)
