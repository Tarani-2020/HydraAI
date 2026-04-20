from __future__ import annotations

import json

import httpx


class IpLookup:
    def __init__(self) -> None:
        self.func = self.lookup_ip

    def run(self, inputs: dict):
        return self.lookup_ip()

    def lookup_ip(self) -> str:
        """Look up geolocation information for the current public IP address

        Args:
          None: This tool takes no arguments

        Returns:
          A JSON string with geolocation details for the current public IP address
        """
        ip = self._get_public_ip()

        url = f"https://ipwho.is/{ip}"
        try:
            with httpx.Client(timeout=10.0, follow_redirects=True) as client:
                response = client.get(url)
                response.raise_for_status()
                data = response.json()
        except httpx.HTTPError as exc:
            return json.dumps({"error": f"Lookup request failed: {exc}", "ip": ip}, ensure_ascii=False)

        if not data.get("success", False):
            return json.dumps({"error": data.get("message", "Lookup failed"), "ip": ip}, ensure_ascii=False)

        result = {
            "ip": data.get("ip"),
            "type": data.get("type"),
            "continent": data.get("continent"),
            "country": data.get("country"),
            "region": data.get("region"),
            "city": data.get("city"),
            "latitude": data.get("latitude"),
            "longitude": data.get("longitude"),
            "postal": data.get("postal"),
            "connection": data.get("connection", {}),
            "timezone": data.get("timezone", {}),
        }
        return json.dumps(result, ensure_ascii=False)

    def _get_public_ip(self) -> str:
        with httpx.Client(timeout=10.0, follow_redirects=True) as client:
            response = client.get("https://api.ipify.org?format=json")
            response.raise_for_status()
            data = response.json()

        ip = str(data.get("ip", "")).strip()
        if not ip:
            raise ValueError("Could not determine public IP address.")
        return ip
