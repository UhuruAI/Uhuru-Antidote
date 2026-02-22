"""Google Places skill for Antidote.

Uses the Google Maps Places API to find nearby businesses, restaurants,
services, and points of interest.

Requires a Google Maps API key stored in Antidote's SecretStore under
"GOOGLE_MAPS_API_KEY". Get a key at: https://console.cloud.google.com/

Enable the following APIs on the key:
  - Places API
  - Geocoding API (optional, improves location lookups)

Tools provided:
  search_places  — find businesses/places near a location

Dependencies:
    pip install googlemaps
"""

from __future__ import annotations

import logging

from antidote.tools.base import BaseTool, ToolResult

logger = logging.getLogger(__name__)


class SearchPlacesTool(BaseTool):
    """Search for nearby places using Google Maps Places API."""

    name = "search_places"
    description = (
        "Search for nearby businesses, restaurants, services, or places of interest. "
        "Requires a Google Maps API key (GOOGLE_MAPS_API_KEY in secrets). "
        "Examples: 'coffee shops near London Bridge', 'accountants in Manchester'."
    )
    parameters = {
        "type": "object",
        "properties": {
            "query": {
                "type": "string",
                "description": "What to search for (e.g. 'Italian restaurant', 'gym', 'pharmacy').",
            },
            "location": {
                "type": "string",
                "description": "Near where to search (e.g. 'London Bridge', 'San Francisco, CA').",
            },
            "radius_km": {
                "type": "number",
                "description": "Search radius in kilometres (default 5, max 50).",
                "default": 5,
            },
            "limit": {
                "type": "integer",
                "description": "Maximum number of results to return (default 5, max 10).",
                "default": 5,
            },
        },
        "required": ["query", "location"],
    }

    def __init__(self, api_key: str) -> None:
        self._api_key = api_key

    async def execute(self, **kwargs) -> ToolResult:
        query = kwargs.get("query", "").strip()
        location = kwargs.get("location", "").strip()
        radius_km = min(float(kwargs.get("radius_km", 5)), 50)
        limit = min(int(kwargs.get("limit", 5)), 10)

        if not query:
            return ToolResult(success=False, output="", error="query is required")
        if not location:
            return ToolResult(success=False, output="", error="location is required")

        try:
            import googlemaps
        except ImportError:
            return ToolResult(
                success=False,
                output="",
                error=(
                    "googlemaps not installed. "
                    "Install with: pip install googlemaps"
                ),
            )

        try:
            import asyncio
            loop = asyncio.get_running_loop()
            client = googlemaps.Client(key=self._api_key)

            # Geocode the location string to lat/lng
            geo_result = await loop.run_in_executor(
                None, lambda: client.geocode(location)
            )
            if not geo_result:
                return ToolResult(
                    success=False,
                    output="",
                    error=f"Could not geocode location: '{location}'",
                )

            latlng = geo_result[0]["geometry"]["location"]

            # Text search for places
            places_result = await loop.run_in_executor(
                None,
                lambda: client.places(
                    query=f"{query} near {location}",
                    location=latlng,
                    radius=int(radius_km * 1000),
                ),
            )

            results = places_result.get("results", [])
            if not results:
                return ToolResult(
                    success=True,
                    output=f"No '{query}' found near '{location}' within {radius_km}km.",
                )

            lines = [f"Found {len(results[:limit])} result(s) for '{query}' near '{location}':\n"]
            for i, place in enumerate(results[:limit], 1):
                name = place.get("name", "Unknown")
                address = place.get("formatted_address", place.get("vicinity", ""))
                rating = place.get("rating")
                rating_str = f" ★{rating}" if rating else ""
                open_now = place.get("opening_hours", {}).get("open_now")
                open_str = ""
                if open_now is True:
                    open_str = " — Open now"
                elif open_now is False:
                    open_str = " — Closed"
                lines.append(f"{i}. {name}{rating_str}{open_str}")
                if address:
                    lines.append(f"   {address}")

            return ToolResult(success=True, output="\n".join(lines))

        except Exception as exc:
            err = str(exc)
            if "REQUEST_DENIED" in err or "invalid" in err.lower():
                return ToolResult(
                    success=False,
                    output="",
                    error=(
                        "Google Maps API request denied. "
                        "Check that GOOGLE_MAPS_API_KEY is valid and Places API is enabled."
                    ),
                )
            return ToolResult(success=False, output="", error=f"Places search error: {exc}")


def get_tools(config=None) -> list[BaseTool]:
    """Return tools provided by the places skill (empty if no API key)."""
    if config is None:
        return []
    api_key = config.get_secret("GOOGLE_MAPS_API_KEY")
    if not api_key:
        logger.info(
            "Places skill: GOOGLE_MAPS_API_KEY not set — search_places disabled. "
            "Add it via: antidote secrets set GOOGLE_MAPS_API_KEY <your-key>"
        )
        return []
    return [SearchPlacesTool(api_key)]
