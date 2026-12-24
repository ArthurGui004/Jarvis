"""Provider contract shared by model integrations."""

from typing import Protocol


class ProviderUnavailableError(RuntimeError):
    """A model provider could not produce a response."""


class ModelProvider(Protocol):
    """Return raw structured JSON for backend validation."""

    async def generate_intent(self, message: str) -> str:
        """Interpret one user message and return the model's JSON text."""
