"""Geometry helpers: great-circle distances, cumulative route mileposts, unit-sphere vectors."""

from __future__ import annotations

import math

import numpy as np

EARTH_RADIUS_MILES = 3958.7613


def haversine_miles(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = phi2 - phi1
    dlmb = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlmb / 2) ** 2
    return 2 * EARTH_RADIUS_MILES * math.asin(min(1.0, math.sqrt(a)))


def to_unit_vectors(lat_deg: np.ndarray, lon_deg: np.ndarray) -> np.ndarray:
    """(N,) lat/lon degrees -> (N,3) points on the unit sphere.

    Euclidean distance between these points is a monotonic function of the great-circle
    distance, so a KD-tree over them gives correct corridor queries worldwide.
    """
    lat = np.radians(lat_deg)
    lon = np.radians(lon_deg)
    cos_lat = np.cos(lat)
    return np.column_stack((cos_lat * np.cos(lon), cos_lat * np.sin(lon), np.sin(lat)))


def miles_to_chord(miles: float) -> float:
    """Euclidean (unit-sphere) distance equivalent to a great-circle distance in miles."""
    return 2 * math.sin(miles / (2 * EARTH_RADIUS_MILES))


def chord_to_miles(chord: np.ndarray | float) -> np.ndarray | float:
    return 2 * EARTH_RADIUS_MILES * np.arcsin(np.clip(np.asarray(chord) / 2, 0.0, 1.0))


def densify_polyline(lonlat: np.ndarray, max_segment_miles: float = 5.0) -> np.ndarray:
    """Insert evenly spaced points along segments longer than ``max_segment_miles``.

    Keeps KD-tree corridor queries accurate even when the routing engine returns
    a simplified polyline with long straight highway segments.
    """
    if len(lonlat) < 2:
        return lonlat
    lat = np.radians(lonlat[:, 1])
    lon = np.radians(lonlat[:, 0])
    dlat = np.diff(lat)
    dlon = np.diff(lon)
    a = np.sin(dlat / 2) ** 2 + np.cos(lat[:-1]) * np.cos(lat[1:]) * np.sin(dlon / 2) ** 2
    seg_miles = 2 * EARTH_RADIUS_MILES * np.arcsin(np.minimum(1.0, np.sqrt(a)))

    counts = np.maximum(1, np.ceil(seg_miles / max_segment_miles).astype(np.int64))
    if np.all(counts == 1):
        return lonlat

    parts = []
    for i, n in enumerate(counts):
        if n == 1:
            parts.append(lonlat[i : i + 1])
        else:
            t = np.linspace(0.0, 1.0, n, endpoint=False)[:, None]
            parts.append(lonlat[i] + t * (lonlat[i + 1] - lonlat[i]))
    parts.append(lonlat[-1:])
    return np.vstack(parts)


def cumulative_miles(lonlat: np.ndarray, total_miles: float) -> np.ndarray:
    """Milepost (miles from start) for each vertex of a [lon, lat] polyline.

    The haversine sum is rescaled so the last milepost equals the routing engine's
    reported distance (road distance differs slightly from polyline geometry).
    """
    if len(lonlat) == 0:
        return np.zeros(0)
    lat = np.radians(lonlat[:, 1])
    lon = np.radians(lonlat[:, 0])
    dlat = np.diff(lat)
    dlon = np.diff(lon)
    a = np.sin(dlat / 2) ** 2 + np.cos(lat[:-1]) * np.cos(lat[1:]) * np.sin(dlon / 2) ** 2
    seg = 2 * EARTH_RADIUS_MILES * np.arcsin(np.minimum(1.0, np.sqrt(a)))
    cum = np.concatenate(([0.0], np.cumsum(seg)))
    if cum[-1] > 0 and total_miles > 0:
        cum *= total_miles / cum[-1]
    return cum
