"""HTTP project search and central confirmation request routes."""

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field
from pathlib import Path

router = APIRouter(prefix="/api/projects", tags=["projects"])


class SearchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=200)


class OpenRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=200)
    path: str = Field(min_length=1, max_length=2000)


@router.post("/search")
async def search_projects(payload: SearchRequest, request: Request):
    try:
        matches = request.app.state.project_service.matches(payload.name)
    except (OSError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"matches": [{"name": path.name, "path": str(path)} for path in matches]}


@router.post("/open")
async def prepare_project_open(payload: OpenRequest, request: Request):
    try:
        project = request.app.state.project_service.validate_target(payload.path)
        if project.name.casefold() != Path(payload.name).name.casefold():
            raise ValueError("O projeto não corresponde à busca na pasta configurada.")
    except (OSError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    action = request.app.state.action_confirmation_service.request_target(
        "projects.open_project", {"project_path": str(project)}, f"Abrir {project.name} no editor ({project})"
    )
    return {"pending_action": action.public()}
