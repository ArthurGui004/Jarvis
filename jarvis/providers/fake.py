"""Deterministic provider for HTTP tests and local development."""


class FakeModelProvider:
    """Return a configured JSON response without network access."""

    def __init__(self, response: str):
        self.response = response
        self.messages: list[str] = []

    async def generate_intent(self, message: str) -> str:
        self.messages.append(message)
        return self.response
