"""Application factory and HTTP entry point for Jarvis."""

from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from jarvis.routers import calendar, projects, research

BASE_DIR = Path(__file__).resolve().parent.parent
TEMPLATES_DIR = BASE_DIR / "templates"
STATIC_DIR = BASE_DIR / "static"


def create_app() -> FastAPI:
    """Build the FastAPI application with its local web interface."""
    application = FastAPI(
        title="Jarvis",
        description="Assistente pessoal local para projetos, pesquisa e agenda.",
        version="0.1.0",
    )
    templates = Jinja2Templates(directory=str(TEMPLATES_DIR))
    application.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    application.include_router(projects.router)
    application.include_router(research.router)
    application.include_router(calendar.router)

    @application.get("/", name="home")
    async def home(request: Request):
        return templates.TemplateResponse(
            request=request,
            name="index.html",
            context={"title": "Jarvis"},
        )

    @application.get("/health", name="health")
    async def health():
        return {"status": "ok", "service": "jarvis"}

    return application


app = create_app()
