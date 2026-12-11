"""Offline US place lookup built from the US Census Gazetteer (2024).

Used for two things:
  1. Geocoding fuel stations once, at load time (city centroid).
  2. Resolving "City, ST" request inputs at request time with zero external calls.
"""

from __future__ import annotations

import csv
import re
from dataclasses import dataclass
from pathlib import Path

US_STATE_CODES = frozenset(
    {
        "AL", "AK", "AZ", "AR", "CA", "CO", "CT", "DE", "FL", "GA", "HI", "ID", "IL",
        "IN", "IA", "KS", "KY", "LA", "ME", "MD", "MA", "MI", "MN", "MS", "MO", "MT",
        "NE", "NV", "NH", "NJ", "NM", "NY", "NC", "ND", "OH", "OK", "OR", "PA", "RI",
        "SC", "SD", "TN", "TX", "UT", "VT", "VA", "WA", "WV", "WI", "WY", "DC",
    }
)  # fmt: skip

STATE_NAME_TO_CODE = {
    "alabama": "AL", "alaska": "AK", "arizona": "AZ", "arkansas": "AR", "california": "CA",
    "colorado": "CO", "connecticut": "CT", "delaware": "DE", "florida": "FL", "georgia": "GA",
    "hawaii": "HI", "idaho": "ID", "illinois": "IL", "indiana": "IN", "iowa": "IA",
    "kansas": "KS", "kentucky": "KY", "louisiana": "LA", "maine": "ME", "maryland": "MD",
    "massachusetts": "MA", "michigan": "MI", "minnesota": "MN", "mississippi": "MS",
    "missouri": "MO", "montana": "MT", "nebraska": "NE", "nevada": "NV",
    "new hampshire": "NH", "new jersey": "NJ", "new mexico": "NM", "new york": "NY",
    "north carolina": "NC", "north dakota": "ND", "ohio": "OH", "oklahoma": "OK",
    "oregon": "OR", "pennsylvania": "PA", "rhode island": "RI", "south carolina": "SC",
    "south dakota": "SD", "tennessee": "TN", "texas": "TX", "utah": "UT", "vermont": "VT",
    "virginia": "VA", "washington": "WA", "west virginia": "WV", "wisconsin": "WI",
    "wyoming": "WY", "district of columbia": "DC",
}  # fmt: skip

_SUFFIX_RE = re.compile(
    r"\s+(city and borough|city|town|village|cdp|borough|municipality|township|"
    r"plantation|urban county|metro government)$"
)
_ZIP_RE = re.compile(r"\s*\d{5}(-\d{4})?$")
_CITY_STATE_NO_COMMA_RE = re.compile(r"^(.+?)\s+([A-Za-z]{2})$")


@dataclass(frozen=True)
class Place:
    name: str
    state: str
    latitude: float
    longitude: float
    area_sq_m: float


_PAREN_RE = re.compile(r"\(.*?\)")
_SAINT_RE = re.compile(r"\bsaint\b|\bst\b\.?")
_MOUNT_RE = re.compile(r"\bmount\b|\bmt\b\.?")
_FORT_RE = re.compile(r"\bfort\b|\bft\b\.?")
_NON_ALNUM_RE = re.compile(r"[^a-z0-9]")


def _canonical(text: str) -> str:
    n = _SAINT_RE.sub("st", text)
    n = _MOUNT_RE.sub("mt", n)
    n = _FORT_RE.sub("ft", n)
    return _NON_ALNUM_RE.sub("", n)


def normalize_query_city(name: str) -> str:
    """Key for a city typed by a user or found in the fuel CSV (e.g. 'SAINT PAUL', 'St. Paul')."""
    return _canonical(_PAREN_RE.sub(" ", name.lower()).strip())


def normalize_gazetteer_name(name: str) -> str:
    """Key for a Census place name: also drops the 'city'/'CDP'/'town' type suffix."""
    n = _PAREN_RE.sub(" ", name.lower()).strip()
    n = _SUFFIX_RE.sub("", n).strip()  # "oklahoma city city" -> "oklahoma city"
    return _canonical(n)


def load_place_index(path: Path) -> dict[tuple[str, str], Place]:
    """Return {(normalized_name, state): Place}. Collisions keep the largest place."""
    index: dict[tuple[str, str], Place] = {}
    with open(path, encoding="utf-8-sig", newline="") as fh:
        reader = csv.reader(fh, delimiter="\t")
        header = [h.strip() for h in next(reader)]
        cols = {name: header.index(name) for name in ("USPS", "NAME", "INTPTLAT", "INTPTLONG", "ALAND")}
        for row in reader:
            state = row[cols["USPS"]].strip()
            if state not in US_STATE_CODES:
                continue
            name = row[cols["NAME"]].strip()
            key = (normalize_gazetteer_name(name), state)
            area = float(row[cols["ALAND"]] or 0)
            existing = index.get(key)
            if existing is not None and existing.area_sq_m >= area:
                continue
            index[key] = Place(
                name=name,
                state=state,
                latitude=float(row[cols["INTPTLAT"]]),
                longitude=float(row[cols["INTPTLONG"]]),
                area_sq_m=area,
            )
    return index


def lookup_place(index: dict[tuple[str, str], Place], city: str, state: str) -> Place | None:
    return index.get((normalize_query_city(city), state.upper()))


def parse_city_state(text: str) -> tuple[str, str] | None:
    """Parse 'City, ST', 'City, State Name', 'City ST', or '123 Main St, City, ST 75201'.

    Returns (city, state_code) or None if the text does not look like a city/state pair.
    """
    cleaned = " ".join(text.split())
    parts = [p.strip() for p in cleaned.split(",") if p.strip()]

    if len(parts) >= 2:
        state_part = _ZIP_RE.sub("", parts[-1]).strip()
        city_part = parts[-2]
        state = _to_state_code(state_part)
        if state:
            return city_part, state
        return None

    match = _CITY_STATE_NO_COMMA_RE.match(cleaned)
    if match:
        state = _to_state_code(match.group(2))
        if state:
            return match.group(1).strip(), state
    return None


def _to_state_code(value: str) -> str | None:
    upper = value.strip().upper()
    if upper in US_STATE_CODES:
        return upper
    return STATE_NAME_TO_CODE.get(value.strip().lower())
