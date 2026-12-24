"""Validated conversation contract and backend-owned tool allowlist."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from jarvis.providers.base import ModelProvider, ProviderUnavailableError

ALLOWED_TOOLS = {
    "open_project": "projects.open_project",
    "research": "research.search",
    "calendar": "calendar.read",
}
REQUIRED_PARAMETERS = {
    "chat": set(),
    "unsupported": set(),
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

    intent: Literal["chat", "open_project", "research", "calendar", "unsupported"]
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
