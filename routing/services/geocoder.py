"""Resolve user input ("Dallas, TX") to coordinates.

Order of resolution:
  1. Offline Census gazetteer (0 external calls). Covers "City, ST" inputs.
  2. Nominatim (1 external call, cached). Covers anything else, such as ZIP codes
     or street addresses. Results outside the USA are rejected.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass

import requests
from django.conf import settings
from django.core.cache import cache

from routing.services.places import Place, load_place_index, lookup_place, parse_city_state
from routing.services.router import Point


class GeocodingError(Exception):
    """The input could not be resolved to a US location."""


@dataclass(frozen=True)
class ResolvedLocation:
    label: str
    point: Point
    source: str  # "gazetteer" | "nominatim"
    external_calls: int


_places_index: dict | None = None


def _get_places_index() -> dict:
    global _places_index
    if _places_index is None:
        _places_index = load_place_index(settings.FUEL_ROUTE["PLACES_PATH"])
    return _places_index


def geocode(text: str) -> ResolvedLocation:
    query = " ".join(text.split())
    if not query:
        raise GeocodingError("Location is empty")

    parsed = parse_city_state(query)
    if parsed:
        city, state = parsed
        place = lookup_place(_get_places_index(), city, state)
        if place is not None:
            return _from_place(place)
    elif _looks_like_non_us_region(query):
        raise GeocodingError(f"'{query}' is not within the USA")

    return _geocode_nominatim(query)


def _looks_like_non_us_region(query: str) -> bool:
    """'Toronto, ON' or 'Vancouver, BC': a trailing 2-letter code that is not a US state."""
    last = query.rsplit(",", 1)[-1].strip()
    return len(query.split(",")) > 1 and len(last) == 2 and last.isalpha()


def _from_place(place: Place) -> ResolvedLocation:
    return ResolvedLocation(
        label=f"{place.name}, {place.state}",
        point=Point(lat=place.latitude, lon=place.longitude),
        source="gazetteer",
        external_calls=0,
    )


def _geocode_nominatim(query: str) -> ResolvedLocation:
    cfg = settings.FUEL_ROUTE
    cache_key = "geocode:nominatim:" + hashlib.sha1(query.lower().encode()).hexdigest()
    cached = cache.get(cache_key)
    if cached is not None:
        return ResolvedLocation(
            label=cached["label"],
            point=Point(**cached["point"]),
            source="nominatim",
            external_calls=0,
        )

    try:
        response = requests.get(
            cfg["NOMINATIM_URL"],
            params={
                "q": query,
                "format": "jsonv2",
                "limit": 1,
                "countrycodes": "us",
                "addressdetails": 1,
            },
            headers={"User-Agent": cfg["HTTP_USER_AGENT"]},
            timeout=cfg["HTTP_TIMEOUT_SECONDS"],
        )
        response.raise_for_status()
        results = response.json()
    except (requests.RequestException, ValueError) as exc:
        raise GeocodingError(f"Geocoding service failed for '{query}'") from exc

    if not results:
        raise GeocodingError(f"Could not find a US location for '{query}'")

    hit = results[0]
    address = hit.get("address", {})
    if address.get("country_code", "").lower() != "us":
        raise GeocodingError(f"'{query}' is not within the USA")

    label = hit.get("display_name", query)
    point = {"lat": float(hit["lat"]), "lon": float(hit["lon"])}
    cache.set(cache_key, {"label": label, "point": point}, cfg["ROUTE_CACHE_SECONDS"])
    return ResolvedLocation(
        label=label,
        point=Point(**point),
        source="nominatim",
        external_calls=1,
    )
