"""HTTP API for structured conversation and intent interpretation."""

from fastapi import APIRouter, HTTPException, Request

from jarvis.conversation import ConversationRequest, ConversationService, InvalidModelIntentError
from jarvis.providers.gemini import ProviderUnavailableError

router = APIRouter(prefix="/api/conversation", tags=["conversation"])


@router.post("")
async def converse(payload: ConversationRequest, request: Request):
    service: ConversationService = request.app.state.conversation_service
    try:
        return await service.respond(payload.message)
    except InvalidModelIntentError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except ProviderUnavailableError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
