"""Find stations near a route using a KD-tree over the route's vertices.

One vectorized query finds, for every station, its nearest route vertex. That
single lookup gives both the station's milepost (distance along the route) and its
detour (distance off the route), so the 2D map problem becomes a 1D list of stops.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy.spatial import cKDTree

from routing.services.geo import chord_to_miles, miles_to_chord
from routing.services.stations import StationStore


@dataclass(frozen=True)
class CandidateStops:
    station_indices: np.ndarray  # indices into the StationStore arrays
    mileposts: np.ndarray  # miles from origin along the route
    detour_miles: np.ndarray  # distance from the station to the route


def find_candidate_stops(
    store: StationStore,
    route_xyz: np.ndarray,
    route_mileposts: np.ndarray,
    corridor_miles: float,
) -> CandidateStops:
    if len(route_xyz) == 0 or len(store) == 0:
        empty = np.zeros(0)
        return CandidateStops(np.zeros(0, dtype=np.int64), empty, empty)

    tree = cKDTree(route_xyz)
    chord_limit = miles_to_chord(corridor_miles)
    distances, nearest = tree.query(store.xyz, distance_upper_bound=chord_limit)

    hit = np.isfinite(distances)
    station_indices = np.flatnonzero(hit)
    nearest_hit = nearest[hit]
    return CandidateStops(
        station_indices=station_indices,
        mileposts=route_mileposts[nearest_hit],
        detour_miles=np.asarray(chord_to_miles(distances[hit])),
    )
