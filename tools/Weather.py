from __future__ import annotations

import httpx


WEATHER_CODES = {
    0: "Clear sky",
    1: "Mainly clear",
    2: "Partly cloudy",
    3: "Overcast",
    45: "Fog",
    48: "Depositing rime fog",
    51: "Light drizzle",
    53: "Moderate drizzle",
    55: "Dense drizzle",
    61: "Slight rain",
    63: "Moderate rain",
    65: "Heavy rain",
    71: "Slight snow",
    73: "Moderate snow",
    75: "Heavy snow",
    80: "Rain showers",
    81: "Heavy rain showers",
    82: "Violent rain showers",
    95: "Thunderstorm",
}


class Weather:
    def __init__(self) -> None:
        self.func = self.get_weather

    def run(self, inputs: dict):
        location = str(inputs.get("location", "")).strip()
        return self.get_weather(location)

    def get_weather(self, location: str) -> str:
        """Get the current weather for a location

        Args:
          location: The city or location name to get weather for(just like 'Berlin')

        Returns:
          A readable text description of the current weather at the matched location
        """
        if not location:
            return "Error: Missing required argument: location"

        with httpx.Client(timeout=15.0, follow_redirects=True) as client:
            geo_response = client.get(
                "https://geocoding-api.open-meteo.com/v1/search",
                params={"name": location, "count": 1, "language": "en", "format": "json"},
                headers={"User-Agent": "HydraAI/0.1"},
            )
            geo_response.raise_for_status()
            geo_data = geo_response.json()
            matches = geo_data.get("results") or []
            if not matches:
                return f'No weather location found for "{location}".'

            match = matches[0]
            weather_response = client.get(
                "https://api.open-meteo.com/v1/forecast",
                params={
                    "latitude": match["latitude"],
                    "longitude": match["longitude"],
                    "current": "temperature_2m,weather_code,wind_speed_10m",
                },
                headers={"User-Agent": "HydraAI/0.1"},
            )
            weather_response.raise_for_status()
            weather_data = weather_response.json()

        current = weather_data.get("current", {})
        chosen_location = ", ".join(
            part for part in [match.get("name"), match.get("admin1"), match.get("country")] if part
        )
        weather_text = WEATHER_CODES.get(current.get("weather_code"), "Unknown conditions")
        temperature = current.get("temperature_2m")
        wind_speed = current.get("wind_speed_10m")
        return (
            f"Current weather for {chosen_location}: "
            f"{temperature}°C, {weather_text}, wind {wind_speed} km/h."
        )
