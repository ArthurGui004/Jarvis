"""HTTP API for structured conversation and intent interpretation."""

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from jarvis.conversation import ConversationRequest, ConversationService, InvalidModelIntentError
from jarvis.providers.base import ProviderUnavailableError

router = APIRouter(prefix="/api/conversation", tags=["conversation"])


class ConfirmationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    action_id: str = Field(min_length=1, max_length=128)
    decision: str = Field(min_length=1, max_length=16)


@router.post("")
async def converse(payload: ConversationRequest, request: Request):
    service: ConversationService = request.app.state.conversation_service
    try:
        result = await service.respond(payload.message)
        if result.get("tool"):
            action = request.app.state.action_confirmation_service.request(result["intent"], result["parameters"])
            result["pending_action"] = action.public()
        return result
    except InvalidModelIntentError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except ProviderUnavailableError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@router.get("/pending")
async def pending_action(request: Request):
    action = request.app.state.action_confirmation_service.current()
    return {"pending_action": action.public() if action else None}


@router.post("/confirmation")
async def resolve_confirmation(payload: ConfirmationRequest, request: Request):
    if payload.decision not in {"confirm", "cancel"}:
        raise HTTPException(status_code=422, detail="Escolha confirmar ou cancelar.")
    try:
        return request.app.state.action_confirmation_service.resolve(payload.action_id, payload.decision)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
