from __future__ import annotations

import json

import httpx


class UrlOpen:
    def __init__(self) -> None:
        self.func = self.open_url

    def run(self, inputs: dict):
        url = str(inputs.get("url", "")).strip()
        return self.open_url(url)

    def open_url(self, url: str) -> str:
        """Open a URL and return its textual contents

        Args:
          url: The URL to fetch and read

        Returns:
          A JSON string with the final URL, status code, and page text
        """
        if not url:
            return json.dumps({"error": "Missing required argument: url"})

        with httpx.Client(timeout=15.0, follow_redirects=True) as client:
            response = client.get(url, headers={"User-Agent": "HydraAI/0.1"})
            response.raise_for_status()

        text = response.text.strip()
        if len(text) > 12000:
            text = text[:12000] + "\n...[truncated]"

        result = {
            "url": str(response.url),
            "status_code": response.status_code,
            "text": text,
        }
        return json.dumps(result, ensure_ascii=False)
