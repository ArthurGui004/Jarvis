"""HTTP boundary for provider-neutral research and vault saving."""

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

router = APIRouter(prefix="/api/research", tags=["research"])


class ResearchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    topic: str = Field(min_length=2, max_length=300)


@router.post("")
async def create_research(payload: ResearchRequest, request: Request):
    service = request.app.state.research_service
    if service is None:
        raise HTTPException(status_code=503, detail="Provedor de pesquisa não configurado.")
    try:
        return await service.research_and_save(payload.topic)
    except OSError as exc:
        raise HTTPException(status_code=500, detail="Não foi possível salvar a pesquisa no Obsidian.") from exc
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Não foi possível concluir a pesquisa.") from exc
