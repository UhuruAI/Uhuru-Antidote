"""Weather skill for Antidote.

Uses the free Open-Meteo API (https://open-meteo.com) — no API key required.
Geocoding is done via the Open-Meteo geocoding endpoint (also free, no key).

Tools provided:
  get_weather  — current conditions + 3-day forecast for any city/location

Dependencies: none beyond the standard library (uses urllib).
"""

from __future__ import annotations

import json
import logging
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

from antidote.tools.base import BaseTool, ToolResult

logger = logging.getLogger(__name__)

_GEOCODE_URL = "https://geocoding-api.open-meteo.com/v1/search"
_WEATHER_URL = "https://api.open-meteo.com/v1/forecast"

_WMO_CODES = {
    0: "Clear sky", 1: "Mainly clear", 2: "Partly cloudy", 3: "Overcast",
    45: "Fog", 48: "Depositing rime fog",
    51: "Light drizzle", 53: "Moderate drizzle", 55: "Dense drizzle",
    61: "Slight rain", 63: "Moderate rain", 65: "Heavy rain",
    71: "Slight snow", 73: "Moderate snow", 75: "Heavy snow",
    80: "Slight showers", 81: "Moderate showers", 82: "Violent showers",
    95: "Thunderstorm", 96: "Thunderstorm with hail", 99: "Heavy thunderstorm with hail",
}


def _fetch_json(url: str) -> dict:
    """Fetch JSON from a URL using only stdlib."""
    req = urllib.request.Request(url, headers={"User-Agent": "Antidote/1.0"})
    with urllib.request.urlopen(req, timeout=10) as resp:
        return json.loads(resp.read())


def _geocode(location: str) -> tuple[float, float, str] | None:
    """Return (latitude, longitude, display_name) or None if not found."""
    params = urllib.parse.urlencode({"name": location, "count": 1, "language": "en", "format": "json"})
    data = _fetch_json(f"{_GEOCODE_URL}?{params}")
    results = data.get("results")
    if not results:
        return None
    r = results[0]
    name = r.get("name", location)
    country = r.get("country", "")
    display = f"{name}, {country}".strip(", ")
    return r["latitude"], r["longitude"], display


def _get_forecast(lat: float, lon: float) -> dict[str, Any]:
    """Fetch current weather + 3-day daily forecast from Open-Meteo."""
    params = urllib.parse.urlencode({
        "latitude": lat,
        "longitude": lon,
        "current": ",".join([
            "temperature_2m", "apparent_temperature", "relative_humidity_2m",
            "wind_speed_10m", "weathercode", "precipitation",
        ]),
        "daily": ",".join([
            "weathercode", "temperature_2m_max", "temperature_2m_min",
            "precipitation_sum", "wind_speed_10m_max",
        ]),
        "forecast_days": 3,
        "timezone": "auto",
    })
    return _fetch_json(f"{_WEATHER_URL}?{params}")


def _format_weather(location_name: str, data: dict) -> str:
    """Format weather data into a readable string."""
    current = data.get("current", {})
    daily = data.get("daily", {})

    temp = current.get("temperature_2m", "?")
    feels = current.get("apparent_temperature", "?")
    humidity = current.get("relative_humidity_2m", "?")
    wind = current.get("wind_speed_10m", "?")
    precip = current.get("precipitation", 0)
    code = current.get("weathercode", 0)
    condition = _WMO_CODES.get(code, f"Code {code}")
    units = data.get("current_units", {})
    temp_unit = units.get("temperature_2m", "°C")
    wind_unit = units.get("wind_speed_10m", "km/h")

    lines = [
        f"Weather for {location_name}:",
        f"  Condition:   {condition}",
        f"  Temperature: {temp}{temp_unit} (feels like {feels}{temp_unit})",
        f"  Humidity:    {humidity}%",
        f"  Wind:        {wind} {wind_unit}",
        f"  Precip now:  {precip} mm",
        "",
        "3-day forecast:",
    ]

    dates = daily.get("time", [])
    max_temps = daily.get("temperature_2m_max", [])
    min_temps = daily.get("temperature_2m_min", [])
    codes = daily.get("weathercode", [])
    precip_sums = daily.get("precipitation_sum", [])

    for i, date in enumerate(dates[:3]):
        day_code = codes[i] if i < len(codes) else 0
        day_cond = _WMO_CODES.get(day_code, f"Code {day_code}")
        hi = max_temps[i] if i < len(max_temps) else "?"
        lo = min_temps[i] if i < len(min_temps) else "?"
        rain = precip_sums[i] if i < len(precip_sums) else 0
        lines.append(
            f"  {date}: {day_cond}, {lo}–{hi}{temp_unit}, rain {rain}mm"
        )

    return "\n".join(lines)


class GetWeatherTool(BaseTool):
    """Get current weather and 3-day forecast for any location."""

    name = "get_weather"
    description = (
        "Get the current weather conditions and 3-day forecast for any city or location. "
        "No API key required. "
        "Examples: 'London', 'New York', 'Tokyo', 'Sydney, Australia'."
    )
    parameters = {
        "type": "object",
        "properties": {
            "location": {
                "type": "string",
                "description": "City name or location (e.g. 'London', 'Paris, France', 'New York').",
            },
        },
        "required": ["location"],
    }

    def __init__(self, config=None) -> None:
        self._config = config

    async def execute(self, **kwargs) -> ToolResult:
        location = kwargs.get("location", "").strip()
        if not location:
            return ToolResult(success=False, output="", error="location is required")

        try:
            import asyncio
            loop = asyncio.get_running_loop()

            geo = await loop.run_in_executor(None, lambda: _geocode(location))
            if geo is None:
                return ToolResult(
                    success=False,
                    output="",
                    error=f"Location '{location}' not found. Try a different spelling or add the country name.",
                )

            lat, lon, display_name = geo
            data = await loop.run_in_executor(None, lambda: _get_forecast(lat, lon))
            formatted = _format_weather(display_name, data)
            return ToolResult(success=True, output=formatted)

        except urllib.error.URLError as exc:
            return ToolResult(
                success=False, output="", error=f"Network error fetching weather: {exc}"
            )
        except Exception as exc:
            return ToolResult(success=False, output="", error=f"Weather error: {exc}")


def get_tools(config=None) -> list[BaseTool]:
    """Return tools provided by the weather skill."""
    return [GetWeatherTool(config)]
