"""Research formatting and safe Markdown persistence in the configured vault."""

import re
from datetime import datetime
from pathlib import Path
from collections.abc import Callable

from jarvis.providers.research_base import ResearchProvider, ResearchResult


class ResearchService:
    def __init__(self, provider: ResearchProvider, obsidian_dir: Path | Callable[[], Path]):
        self.provider = provider
        self._obsidian_dir = obsidian_dir

    async def research_and_save(self, topic: str) -> dict[str, object]:
        result = await self.provider.research(topic)
        markdown = format_research_markdown(topic, result)
        configured_dir = self._obsidian_dir() if callable(self._obsidian_dir) else self._obsidian_dir
        folder = configured_dir.resolve() / "99 - Jarvis" / "Pesquisas"
        folder.mkdir(parents=True, exist_ok=True)
        base = safe_filename(topic)
        path = folder / f"{base}.md"
        suffix = 2
        while True:
            try:
                with path.open("x", encoding="utf-8", newline="\n") as file:
                    file.write(markdown)
                break
            except FileExistsError:
                path = folder / f"{base}-{suffix}.md"
                suffix += 1
        return {"topic": topic, "summary": result.summary.strip(), "sources": [{"title": s.title, "url": s.url} for s in result.sources], "saved_to": str(path)}


def safe_filename(topic: str) -> str:
    name = re.sub(r"[^\w -]+", "", topic, flags=re.UNICODE).strip().replace(" ", "-")
    name = re.sub(r"-+", "-", name).strip(".-_")[:80]
    return name or "pesquisa"


def format_research_markdown(topic: str, result: ResearchResult) -> str:
    lines = [f"# Pesquisa: {topic.strip()}", "", "## Resumo", "", result.summary.strip(), "", "## Fontes", ""]
    lines.extend(f"- [{source.title}]({source.url})" for source in result.sources)
    lines.extend(["", f"_Gerado em {datetime.now().astimezone().isoformat(timespec='minutes')}_", ""])
    return "\n".join(lines)
