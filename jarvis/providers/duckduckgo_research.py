"""DuckDuckGo-backed research provider with a provider-neutral result contract."""

import asyncio
from urllib.parse import urlparse

from jarvis.providers.research_base import ResearchResult, ResearchSource


class DuckDuckGoResearchProvider:
    """Search the public web and return sourced excerpts without inventing facts."""

    def __init__(self, max_results: int = 6):
        self.max_results = max(1, min(max_results, 10))

    async def research(self, topic: str) -> ResearchResult:
        return await asyncio.to_thread(self._search, topic)

    def _search(self, topic: str) -> ResearchResult:
        try:
            from ddgs import DDGS
            results = DDGS().text(topic, max_results=self.max_results)
        except Exception as exc:
            raise RuntimeError("O serviço de pesquisa não está disponível.") from exc

        sources = []
        excerpts = []
        seen = set()
        for item in results or []:
            if not isinstance(item, dict):
                continue
            title = str(item.get("title") or "").strip()
            url = str(item.get("href") or item.get("url") or "").strip()
            body = str(item.get("body") or "").strip()
            parsed = urlparse(url)
            if parsed.scheme != "https" or not parsed.netloc or url in seen or not title:
                continue
            seen.add(url)
            sources.append(ResearchSource(title[:300], url))
            if body:
                excerpts.append(f"- **{title}** — {body[:900]}")
        if not sources:
            raise RuntimeError("A pesquisa não retornou fontes utilizáveis. Tente reformular o assunto.")
        summary = (
            "Síntese dos trechos encontrados na pesquisa na web. Os pontos abaixo são excertos resumidos das fontes listadas; "
            "abra os links para conferir o contexto completo e a data de publicação.\n\n"
            + ("\n".join(excerpts) if excerpts else "As fontes foram encontradas, mas não forneceram descrições.")
        )
        return ResearchResult(summary, tuple(sources))
