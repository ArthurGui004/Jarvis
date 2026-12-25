"""Application factory and HTTP entry point for Jarvis."""

from pathlib import Path
import hashlib
import os
import secrets

from fastapi import BackgroundTasks, FastAPI, Request
from fastapi.responses import JSONResponse, RedirectResponse
from starlette.middleware.sessions import SessionMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from jarvis.auth import AuthStore, REQUIRED_CONFIG_FIELDS, load_settings
from jarvis.diagnostics import configure_logging, log_error
from jarvis.conversation import ActionConfirmationService, ConversationService, NoopActionExecutor
from jarvis.providers.base import ModelProvider
from jarvis.providers.gemini import GeminiProvider
from jarvis.providers.duckduckgo_research import DuckDuckGoResearchProvider
from jarvis.research_service import ResearchService
from jarvis.calendar_service import CalendarService
from jarvis.providers.calendar_base import CalendarProvider
from jarvis.providers.google_calendar import GoogleCalendarProvider
from jarvis.projects import ProjectActionExecutor, ProjectService
from jarvis.routers import calendar, conversation, projects, research

BASE_DIR = Path(__file__).resolve().parent.parent
TEMPLATES_DIR = BASE_DIR / "templates"
STATIC_DIR = BASE_DIR / "static"


def create_app(*, data_dir: Path | None = None, session_secret: str | None = None, model_provider: ModelProvider | None = None, action_executor=None, research_provider=None, calendar_provider: CalendarProvider | None = None, shutdown_callback=None) -> FastAPI:
    """Build the FastAPI application with its local web interface."""
    settings = load_settings(data_dir=data_dir)
    logger = configure_logging(settings.data_dir)
    auth_store = AuthStore(settings.config_path)
    application = FastAPI(
        title="Jarvis",
        description="Assistente pessoal local para projetos, pesquisa e agenda.",
        version="0.1.0",
    )
    application.state.auth_store = auth_store
    application.state.instance_id = secrets.token_hex(4)
    application.state.logger = logger
    application.state.shutdown_callback = shutdown_callback
    application.state.conversation_service = ConversationService(model_provider if model_provider is not None else GeminiProvider())
    application.state.project_service = ProjectService(lambda: Path(str(auth_store.config().get("projects_dir", ""))))
    effective_executor = action_executor or ProjectActionExecutor(application.state.project_service, NoopActionExecutor())
    application.state.action_confirmation_service = ActionConfirmationService(effective_executor)
    effective_research_provider = research_provider if research_provider is not None else DuckDuckGoResearchProvider()
    application.state.research_provider = effective_research_provider
    application.state.research_service = ResearchService(
        effective_research_provider,
        lambda: Path(str(auth_store.config().get("obsidian_dir", settings.data_dir))),
    )
    application.state.calendar_provider = calendar_provider if calendar_provider is not None else GoogleCalendarProvider(settings.data_dir)
    application.state.calendar_service = CalendarService(application.state.calendar_provider, lambda: auth_store.config().get("calendar_keywords", []))

    templates = Jinja2Templates(directory=str(TEMPLATES_DIR))
    application.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    application.include_router(projects.router)
    application.include_router(research.router)
    application.include_router(calendar.router)
    application.include_router(conversation.router)

    @application.exception_handler(Exception)
    async def safe_unexpected_error(request: Request, exc: Exception):
        log_error(logger, f"HTTP {request.method} {request.url.path}", exc)
        return JSONResponse({"detail": "Ocorreu um erro interno. Consulte o log local para detalhes."}, status_code=500)

    @application.middleware("http")
    async def protect_local_requests(request: Request, call_next):
        """Reject cross-site writes and requests from non-local origins."""
        host = request.headers.get("host", "").split(":", 1)[0].strip("[]").lower()
        if host not in {"127.0.0.1", "localhost", "::1"}:
            return JSONResponse({"detail": "Origem nÃ£o permitida."}, status_code=403)

        origin = request.headers.get("origin")
        if origin:
            from urllib.parse import urlsplit

            parsed_origin = urlsplit(origin)
            request_host = request.headers.get("host", "").lower()
            if parsed_origin.hostname not in {"127.0.0.1", "localhost", "::1"} or parsed_origin.netloc.lower() != request_host:
                return JSONResponse({"detail": "Origem nÃ£o permitida."}, status_code=403)

        cross_site = request.headers.get("sec-fetch-site", "").lower() == "cross-site"
        oauth_callback_navigation = request.method == "GET" and request.url.path == "/api/calendar/oauth/callback"
        if cross_site and not oauth_callback_navigation:
            return JSONResponse({"detail": "Origem nÃ£o permitida."}, status_code=403)

        # Form CSRF validation happens inside each endpoint. Parsing request.form()
        # in BaseHTTPMiddleware can consume the ASGI request stream before FastAPI
        # handles the route, causing browser submissions to lose their form data.
        if request.method not in {"GET", "HEAD", "OPTIONS"} and request.url.path not in {"/setup", "/login", "/configure", "/logout"}:
            token = request.headers.get("x-csrf-token")
            if not token or not _valid_csrf_token(request.session.get("csrf_token"), token):
                return JSONResponse({"detail": "Token CSRF inválido."}, status_code=403)
        return await call_next(request)

    @application.middleware("http")
    async def require_local_login(request: Request, call_next):
        if request.method not in {"GET", "HEAD", "OPTIONS"} and request.url.path in {"/configure", "/logout"}:
            return await call_next(request)
        if request.url.path.startswith("/static/") or request.url.path in {"/health", "/setup", "/login"}:
            return await call_next(request)
        if not auth_store.has_password():
            return RedirectResponse("/setup", status_code=303)
        if not request.session.get("authenticated"):
            return RedirectResponse("/login", status_code=303)
        if request.url.path != "/configure" and not auth_store.config_complete():
            return RedirectResponse("/configure", status_code=303)
        return await call_next(request)

    # Keep session handling outside the HTTP middleware that reads request.session.
    application.add_middleware(
        SessionMiddleware,
        secret_key=session_secret or settings.session_secret,
        session_cookie="jarvis_session",
        same_site="lax",
        https_only=False,
    )

    @application.get("/setup", name="setup")
    async def setup_page(request: Request):
        if auth_store.has_password():
            return RedirectResponse("/login", status_code=303)
        import secrets

        request.session["csrf_token"] = secrets.token_urlsafe(32)
        logger.info("[CSRF-DIAG] event=issued route=/setup instance=%s pid=%s host=%s cookie_present=%s token_fp=%s", application.state.instance_id, os.getpid(), request.headers.get("host", ""), bool(request.cookies.get("jarvis_session")), _csrf_fingerprint(request.session["csrf_token"]))
        return templates.TemplateResponse(
            request=request,
            name="auth.html",
            context={"title": "Criar senha", "mode": "setup", "csrf_token": request.session["csrf_token"]},
        )

    @application.post("/setup", name="setup_password")
    async def setup_password(request: Request):
        if auth_store.has_password():
            return RedirectResponse("/login", status_code=303)
        form = await request.form()
        session_token = request.session.get("csrf_token")
        submitted_token = form.get("csrf_token")
        if not _valid_csrf_token(session_token, submitted_token):
            logger.warning("[CSRF-DIAG] event=rejected route=/setup instance=%s pid=%s host=%s cookie_present=%s session_fp=%s submitted_fp=%s session_len=%s submitted_len=%s sec_fetch_site=%s origin_present=%s", application.state.instance_id, os.getpid(), request.headers.get("host", ""), bool(request.cookies.get("jarvis_session")), _csrf_fingerprint(session_token), _csrf_fingerprint(submitted_token), len(session_token) if isinstance(session_token, str) else -1, len(submitted_token) if isinstance(submitted_token, str) else -1, request.headers.get("sec-fetch-site", ""), bool(request.headers.get("origin")))
            return JSONResponse({"detail": "Token CSRF inválido."}, status_code=403)
        password = str(form.get("password", ""))
        if len(password) < 12:
            return templates.TemplateResponse(
                request=request,
                name="auth.html",
                context={"title": "Criar senha", "mode": "setup", "csrf_token": request.session["csrf_token"], "error": "Use uma senha com pelo menos 12 caracteres."},
                status_code=400,
            )
        auth_store.set_password(password)
        _refresh_authenticated_session(request)
        return RedirectResponse("/", status_code=303)

    @application.get("/login", name="login")
    async def login_page(request: Request):
        if not auth_store.has_password():
            return RedirectResponse("/setup", status_code=303)
        import secrets

        request.session["csrf_token"] = secrets.token_urlsafe(32)
        logger.info("[CSRF-DIAG] event=issued route=/login instance=%s pid=%s host=%s cookie_present=%s token_fp=%s", application.state.instance_id, os.getpid(), request.headers.get("host", ""), bool(request.cookies.get("jarvis_session")), _csrf_fingerprint(request.session["csrf_token"]))
        return templates.TemplateResponse(
            request=request,
            name="auth.html",
            context={"title": "Entrar", "mode": "login", "csrf_token": request.session["csrf_token"]},
        )

    @application.post("/login", name="login_password")
    async def login_password(request: Request):
        form = await request.form()
        session_token = request.session.get("csrf_token")
        submitted_token = form.get("csrf_token")
        if not _valid_csrf_token(session_token, submitted_token):
            logger.warning("[CSRF-DIAG] event=rejected route=/login instance=%s pid=%s host=%s cookie_present=%s session_fp=%s submitted_fp=%s session_len=%s submitted_len=%s sec_fetch_site=%s origin_present=%s", application.state.instance_id, os.getpid(), request.headers.get("host", ""), bool(request.cookies.get("jarvis_session")), _csrf_fingerprint(session_token), _csrf_fingerprint(submitted_token), len(session_token) if isinstance(session_token, str) else -1, len(submitted_token) if isinstance(submitted_token, str) else -1, request.headers.get("sec-fetch-site", ""), bool(request.headers.get("origin")))
            return JSONResponse({"detail": "Token CSRF inválido."}, status_code=403)
        if not auth_store.verify_password(str(form.get("password", ""))):
            return templates.TemplateResponse(
                request=request,
                name="auth.html",
                context={"title": "Entrar", "mode": "login", "csrf_token": request.session["csrf_token"], "error": "Senha incorreta."},
                status_code=401,
            )
        _refresh_authenticated_session(request)
        return RedirectResponse("/", status_code=303)

    @application.get("/configure", name="configure")
    async def configure_page(request: Request):
        import secrets

        if not request.session.get("csrf_token"):
            request.session["csrf_token"] = secrets.token_urlsafe(32)
        config = auth_store.config()
        return templates.TemplateResponse(
            request=request,
            name="configure.html",
            context={
                "title": "ConfiguraÃ§Ã£o local",
                "csrf_token": request.session["csrf_token"],
                "values": {field: str(config.get(field, "")) for field in REQUIRED_CONFIG_FIELDS},
                "calendar_keywords": ", ".join(config.get("calendar_keywords", [])),
                "google_client_id": getattr(application.state.calendar_provider, "client_id", ""),
                "google_credentials_configured": bool(getattr(application.state.calendar_provider, "client_id", "") and getattr(application.state.calendar_provider, "client_secret", "")),
                "oauth_error": "",
                "errors": {},
            },
        )

    @application.post("/configure", name="save_configuration")
    async def save_configuration(request: Request):
        form = await request.form()
        if not _valid_csrf_token(request.session.get("csrf_token"), form.get("csrf_token")):
            return JSONResponse({"detail": "Token CSRF inválido."}, status_code=403)
        if not request.session.get("authenticated"):
            return RedirectResponse("/login", status_code=303)
        values = {field: str(form.get(field, "")) for field in REQUIRED_CONFIG_FIELDS}
        errors = auth_store.config_errors(values)
        if errors:
            return templates.TemplateResponse(
                request=request,
                name="configure.html",
                context={"title": "ConfiguraÃ§Ã£o local", "csrf_token": request.session["csrf_token"], "values": values, "calendar_keywords": str(form.get("calendar_keywords", "")), "google_client_id": str(form.get("google_client_id", "")), "google_credentials_configured": bool(getattr(application.state.calendar_provider, "client_secret", "")), "oauth_error": "", "errors": errors},
                status_code=400,
            )
        auth_store.save_config(values)
        client_id = str(form.get("google_client_id", "")).strip()
        client_secret = str(form.get("google_client_secret", "")).strip()
        if client_id or client_secret:
            if not client_id or not client_secret:
                config = auth_store.config()
                return templates.TemplateResponse(
                    request=request,
                    name="configure.html",
                    context={
                        "title": "Configuração local",
                        "csrf_token": request.session["csrf_token"],
                        "values": {field: str(config.get(field, "")) for field in REQUIRED_CONFIG_FIELDS},
                        "calendar_keywords": ", ".join(config.get("calendar_keywords", [])),
                        "google_client_id": client_id,
                        "google_credentials_configured": bool(getattr(application.state.calendar_provider, "client_secret", "")),
                        "oauth_error": "Informe o Client ID e o Client Secret juntos.",
                        "errors": {},
                    },
                    status_code=400,
                )
            save_credentials = getattr(application.state.calendar_provider, "save_client_credentials", None)
            if not callable(save_credentials):
                raise HTTPException(status_code=503, detail="Este provedor de agenda não permite configurar credenciais pela interface.")
            save_credentials(client_id, client_secret)
        if "calendar_keywords" in form:
            auth_store.save_calendar_keywords(
                [part.strip() for part in str(form.get("calendar_keywords", "")).replace("\n", ",").split(",") if part.strip()]
            )
        return RedirectResponse("/", status_code=303)

    @application.post("/logout", name="logout")
    async def logout(request: Request):
        form = await request.form()
        if not _valid_csrf_token(request.session.get("csrf_token"), form.get("csrf_token")):
            return JSONResponse({"detail": "Token CSRF inválido."}, status_code=403)
        if not request.session.get("authenticated"):
            return RedirectResponse("/login", status_code=303)
        request.session.clear()
        return RedirectResponse("/login", status_code=303)

    @application.get("/", name="home")
    async def home(request: Request):
        import secrets

        if not request.session.get("csrf_token"):
            request.session["csrf_token"] = secrets.token_urlsafe(32)
        return templates.TemplateResponse(
            request=request,
            name="index.html",
            context={
                "title": "Jarvis",
                "csrf_token": request.session["csrf_token"],
                "calendar_error": request.session.get("calendar_error"),
                "shutdown_available": callable(request.app.state.shutdown_callback),
            },
        )

    @application.get("/health", name="health")
    async def health():
        return {"status": "ok", "service": "jarvis"}

    @application.post("/api/shutdown", name="shutdown")
    async def shutdown(request: Request, background_tasks: BackgroundTasks):
        callback = request.app.state.shutdown_callback
        if not callable(callback):
            return JSONResponse(
                {"detail": "Use Ctrl+C no terminal para encerrar o Jarvis."},
                status_code=503,
            )
        background_tasks.add_task(callback)
        return {"status": "shutting_down"}

    return application


def _refresh_authenticated_session(request: Request) -> None:
    import secrets

    request.session.clear()
    request.session["authenticated"] = True
    request.session["csrf_token"] = secrets.token_urlsafe(32)


def _valid_csrf_token(session_token: object, submitted_token: object) -> bool:
    """Require non-empty string tokens and compare them in constant time."""
    return (
        isinstance(session_token, str)
        and bool(session_token)
        and isinstance(submitted_token, str)
        and bool(submitted_token)
        and secrets.compare_digest(session_token, submitted_token)
    )


app = create_app()

 
def _csrf_fingerprint(value: object) -> str:
    """Return a short, non-reversible diagnostic fingerprint without logging tokens."""
    if not isinstance(value, str) or not value:
        return "missing"
    return hashlib.sha256(value.encode("utf-8")).hexdigest()[:12]
