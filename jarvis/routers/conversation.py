"""HTTP API for conversation with free read tools and confirmed sensitive actions."""

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from jarvis.conversation import ConversationRequest, ConversationService, InvalidModelIntentError
from jarvis.providers.base import ProviderUnavailableError
from jarvis.providers.calendar_base import CalendarIntegrationError

router = APIRouter(prefix="/api/conversation", tags=["conversation"])


class ConfirmationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    action_id: str = Field(min_length=1, max_length=128)
    decision: str = Field(min_length=1, max_length=16)


def _calendar_reply(data: dict[str, object]) -> str:
    important = data.get("important", [])
    secondary = data.get("secondary", [])
    lines = [f"Encontrei {len(important)} evento(s) importante(s) e {len(secondary)} outro(s) nos próximos sete dias."]
    for label, events in (("Importantes", important), ("Outros", secondary)):
        if not events:
            continue
        lines.append(f"\n{label}:")
        for event in events[:12]:
            if isinstance(event, dict):
                lines.append(f"• {event.get('start', 'Data não informada')}: {event.get('summary', 'Evento sem título')}")
    return "\n".join(lines)


@router.post("")
async def converse(payload: ConversationRequest, request: Request):
    service: ConversationService = request.app.state.conversation_service
    try:
        result = await service.respond(payload.message)
        tool = result.get("tool")
        if tool == "projects.open_project":
            matches = request.app.state.project_service.matches(result["parameters"]["project_name"])
            if len(matches) != 1:
                result["project_matches"] = [{"name": path.name, "path": str(path)} for path in matches]
                result["pending_action"] = None
                if not matches:
                    result["project_error"] = "Não encontrei esse projeto na pasta configurada."
                else:
                    result["project_error"] = "Encontrei mais de um projeto. Escolha pelo caminho antes de confirmar."
                return result
            project = matches[0]
            action = request.app.state.action_confirmation_service.request_target(
                "projects.open_project", {"project_path": str(project)}, f"Abrir {project.name} no editor ({project})"
            )
            result["pending_action"] = action.public()
        elif tool == "research.search":
            research = await request.app.state.research_service.research_and_save(result["parameters"]["query"])
            result["research"] = research
            result["reply"] = f"{result['reply']}\n\n{research['summary']}\n\nPesquisa salva em: {research['saved_to']}"
            result["pending_action"] = None
        elif tool == "calendar.read":
            events = await request.app.state.calendar_service.upcoming_events()
            result["calendar"] = events
            result["reply"] = f"{result['reply']}\n\n{_calendar_reply(events)}"
            result["pending_action"] = None
        return result
    except InvalidModelIntentError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except ProviderUnavailableError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except CalendarIntegrationError as exc:
        raise HTTPException(status_code=503, detail="Google Agenda indisponível. Conecte ou verifique a autorização e tente novamente.") from exc
    except OSError as exc:
        raise HTTPException(status_code=500, detail="Não foi possível salvar a pesquisa no Obsidian.") from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail="Não foi possível concluir a pesquisa. Tente novamente.") from exc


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
    except FileNotFoundError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
