"""HTTP boundary for provider-neutral research and vault saving."""

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from jarvis.diagnostics import log_error

router = APIRouter(prefix="/api/research", tags=["research"])


class ResearchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    topic: str = Field(min_length=2, max_length=300)


@router.post("")
async def create_research(payload: ResearchRequest, request: Request):
    service = request.app.state.research_service
    if service is None:
        return JSONResponse({"detail": "Provedor de pesquisa não configurado.", "retry": True}, status_code=503)
    try:
        return await service.research_and_save(payload.topic)
    except OSError as exc:
        log_error(request.app.state.logger, "Research save", exc)
        return JSONResponse({"detail": "Não foi possível salvar a pesquisa no Obsidian. Tente novamente.", "retry": True}, status_code=500)
    except Exception as exc:
        log_error(request.app.state.logger, "Research provider", exc)
        return JSONResponse({"detail": "Não foi possível concluir a pesquisa. Tente novamente.", "retry": True}, status_code=503)
