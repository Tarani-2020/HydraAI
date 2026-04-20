from __future__ import annotations

import re
from html import unescape
from urllib.parse import quote_plus

import httpx


class WebSearch:
    def __init__(self) -> None:
        self.func = self.search_web

    def run(self, inputs: dict):
        query = str(inputs.get("query", "")).strip()
        limit = int(inputs.get("limit", 5) or 5)
        return self.search_web(query, limit)

    def search_web(self, query: str, limit: int) -> str:
        """Search the web for a query and return top results

        Args:
          query: The search query to look up on the web
          limit: The maximum number of search results to return

        Returns:
          A readable text summary of the top search results
        """
        if not query:
            return "Error: Missing required argument: query"

        safe_limit = max(1, min(limit, 10))
        url = f"https://duckduckgo.com/html/?q={quote_plus(query)}"
        with httpx.Client(timeout=10.0, follow_redirects=True) as client:
            response = client.get(url, headers={"User-Agent": "HydraAI/0.1"})
            response.raise_for_status()
            html = response.text

        pattern = re.compile(
            r'<a[^>]*class="result__a"[^>]*href="(?P<href>[^"]+)"[^>]*>(?P<title>.*?)</a>',
            re.IGNORECASE | re.DOTALL,
        )
        results = []
        for match in pattern.finditer(html):
            title = re.sub(r"<.*?>", "", match.group("title"))
            href = unescape(match.group("href"))
            results.append({"title": unescape(title).strip(), "url": href})
            if len(results) >= safe_limit:
                break

        if not results:
            return f'No search results found for "{query}".'

        lines = [f'Search results for "{query}":']
        for index, result in enumerate(results, start=1):
            lines.append(f"{index}. {result['title']}")
            lines.append(f"   {result['url']}")

        return "\n".join(lines)
