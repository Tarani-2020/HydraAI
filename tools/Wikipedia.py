from __future__ import annotations

import re

import httpx


class Wikipedia:
    def __init__(self) -> None:
        self.func = self.search_wikipedia

    def run(self, inputs: dict):
        query = str(inputs.get("query", "")).strip()
        return self.search_wikipedia(query)

    def search_wikipedia(self, query: str) -> str:
        """Search Wikipedia for a topic and return a concise summary

        Args:
          query: The topic or page title to search for on Wikipedia

        Returns:
          A readable text summary of the best matching Wikipedia article
        """
        if not query:
            return "Error: Missing required argument: query"

        with httpx.Client(timeout=15.0, follow_redirects=True) as client:
            search_response = client.get(
                "https://en.wikipedia.org/w/api.php",
                params={
                    "action": "query",
                    "list": "search",
                    "srsearch": query,
                    "format": "json",
                    "utf8": 1,
                },
                headers={"User-Agent": "HydraAI/0.1"},
            )
            search_response.raise_for_status()
            search_data = search_response.json()

            hits = search_data.get("query", {}).get("search", [])
            if not hits:
                return f'No Wikipedia article found for "{query}".'

            title = hits[0]["title"]
            summary_response = client.get(
                f"https://en.wikipedia.org/api/rest_v1/page/summary/{title}",
                headers={"User-Agent": "HydraAI/0.1"},
            )
            summary_response.raise_for_status()
            summary_data = summary_response.json()

        extract = summary_data.get("extract") or "No summary available."
        extract = re.sub(r"\s+", " ", extract).strip()
        page_url = summary_data.get("content_urls", {}).get("desktop", {}).get("page", "")
        return f"{title}\n\n{extract}\n\nSource: {page_url}"
