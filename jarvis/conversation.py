"""Validated conversation contract and backend-owned tool allowlist."""

from typing import Literal
from dataclasses import dataclass
import secrets
import threading
from types import MappingProxyType

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from jarvis.providers.base import ModelProvider, ProviderUnavailableError
from jarvis.diagnostics import log_error
import logging

logger = logging.getLogger("jarvis")

ALLOWED_TOOLS = {
    "open_project": "projects.open_project",
    "research": "research.search",
    "calendar": "calendar.read",
}
REQUIRED_PARAMETERS = {
    "chat": set(),
    "unsupported": set(),
    "mixed": set(),
    "open_project": {"project_name"},
    "research": {"query"},
    "calendar": {"query"},
}


class ConversationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    message: str = Field(min_length=1, max_length=4000)


class ModelIntent(BaseModel):
    """Strict shape returned by the model; tools are not model-controlled."""

    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)

    intent: Literal["chat", "open_project", "research", "calendar", "mixed", "unsupported"]
    parameters: dict[str, str]
    reply: str = Field(min_length=1, max_length=2000)

    @field_validator("reply")
    @classmethod
    def clean_reply(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("A resposta não pode ficar vazia.")
        return cleaned

    @model_validator(mode="after")
    def validate_parameters(self):
        expected = REQUIRED_PARAMETERS[self.intent]
        if set(self.parameters) != expected:
            raise ValueError("Parâmetros incompatíveis com a intenção.")
        if any(not value.strip() or len(value) > 500 for value in self.parameters.values()):
            raise ValueError("Os parâmetros precisam ter texto válido de até 500 caracteres.")
        return self


class InvalidModelIntentError(ValueError):
    """Provider output is malformed or names an unsupported intent."""


@dataclass(frozen=True)
class PendingAction:
    action_id: str
    description: str
    target: tuple[tuple[str, str], ...]
    tool: str

    def public(self) -> dict[str, object]:
        return {"id": self.action_id, "description": self.description, "target": dict(self.target)}


class ActionConfirmationService:
    """Process-local, one-use approval store; execution always uses stored target."""

    def __init__(self, executor):
        self._executor = executor
        self._pending: dict[str, PendingAction] = {}
        self._lock = threading.Lock()

    def request(self, intent: str, parameters: dict[str, str]) -> PendingAction:
        tool = ALLOWED_TOOLS.get(intent)
        if tool is None or set(parameters) != REQUIRED_PARAMETERS.get(intent):
            raise InvalidModelIntentError("A ação solicitada não pode ser confirmada.")
        return self.request_target(tool, parameters, f"Executar {tool}")

    def request_target(self, tool: str, target: dict[str, str], description: str) -> PendingAction:
        if tool not in ALLOWED_TOOLS.values() or not target:
            raise InvalidModelIntentError("A ação solicitada não pode ser confirmada.")
        frozen_target = tuple(sorted((str(key), str(value)) for key, value in target.items()))
        action = PendingAction(secrets.token_urlsafe(24), description, frozen_target, tool)
        with self._lock:
            if self._pending:
                raise InvalidModelIntentError("Resolva a ação pendente antes de solicitar outra.")
            self._pending[action.action_id] = action
        return action

    def current(self) -> PendingAction | None:
        with self._lock:
            return next(iter(self._pending.values()), None)

    def resolve(self, action_id: str, decision: str):
        with self._lock:
            action = self._pending.get(action_id)
            if action is None or self.current_unlocked() is not action:
                raise InvalidModelIntentError("A ação pendente não existe, expirou ou já foi resolvida.")
            if decision not in {"confirm", "cancel"}:
                raise InvalidModelIntentError("Decisão de confirmação inválida.")
            del self._pending[action_id]
        if decision == "cancel":
            return {"status": "cancelled", "action": action.public()}
        result = self._executor.execute(action.tool, MappingProxyType(dict(action.target)))
        return {"status": "confirmed", "action": action.public(), "result": result}

    def current_unlocked(self) -> PendingAction | None:
        return next(iter(self._pending.values()), None)


class NoopActionExecutor:
    """Safe default until real domain tools are introduced."""

    def execute(self, tool: str, target) -> dict[str, str]:
        return {"message": "Ação autorizada; executor ainda não configurado."}


class ConversationService:
    """Validate provider output and derive tools from a fixed backend map."""

    def __init__(self, provider: ModelProvider):
        self.provider = provider

    async def respond(self, message: str) -> dict[str, object]:
        try:
            raw_response = await self.provider.generate_intent(message)
        except (ProviderUnavailableError, InvalidModelIntentError):
            raise
        except Exception as exc:
            log_error(logger, "Conversation provider", exc)
            raise ProviderUnavailableError("O provedor configurado não conseguiu responder.") from exc
        try:
            intent = ModelIntent.model_validate_json(raw_response)
        except (ValidationError, ValueError, TypeError) as exc:
            raise InvalidModelIntentError("A resposta do provedor não atende ao contrato de intenção.") from exc
        if intent.intent == "unsupported":
            raise InvalidModelIntentError("Essa intenção não está disponível.")
        return {
            "reply": intent.reply,
            "intent": intent.intent,
            "parameters": intent.parameters,
            "tool": ALLOWED_TOOLS.get(intent.intent),
        }
