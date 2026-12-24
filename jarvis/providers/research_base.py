"""Provider-neutral contract for topic-focused research."""

from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class ResearchSource:
    title: str
    url: str


@dataclass(frozen=True)
class ResearchResult:
    summary: str
    sources: tuple[ResearchSource, ...]


class ResearchProvider(Protocol):
    async def research(self, topic: str) -> ResearchResult: ...
