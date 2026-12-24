"""Provider contract shared by model integrations."""

from typing import Protocol


class ModelProvider(Protocol):
    """Return raw structured JSON for backend validation."""

    async def generate_intent(self, message: str) -> str:
        """Interpret one user message and return the model's JSON text."""
