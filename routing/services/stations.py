"""In-memory, read-only station index loaded once per process."""

from __future__ import annotations

import threading
from dataclasses import dataclass

import numpy as np

from routing.models import FuelStation
from routing.services.geo import to_unit_vectors


@dataclass(frozen=True)
class StationStore:
    ids: np.ndarray
    names: np.ndarray
    addresses: np.ndarray
    cities: np.ndarray
    states: np.ndarray
    prices: np.ndarray
    lat: np.ndarray
    lon: np.ndarray
    xyz: np.ndarray

    def __len__(self) -> int:
        return len(self.ids)


_store: StationStore | None = None
_lock = threading.Lock()


def get_station_store() -> StationStore:
    global _store
    if _store is None:
        with _lock:
            if _store is None:
                _store = load_station_store()
    return _store


def reset_station_store() -> None:
    global _store
    with _lock:
        _store = None


def load_station_store() -> StationStore:
    rows = list(
        FuelStation.objects.values_list(
            "id", "name", "address", "city", "state", "retail_price", "latitude", "longitude"
        )
    )
    if not rows:
        from django.core.exceptions import ImproperlyConfigured

        raise ImproperlyConfigured(
            "No fuel stations loaded. Run: python manage.py load_fuel_stations"
        )
    cols = list(zip(*rows))
    lat = np.asarray(cols[6], dtype=np.float64)
    lon = np.asarray(cols[7], dtype=np.float64)
    return StationStore(
        ids=np.asarray(cols[0], dtype=np.int64),
        names=np.asarray(cols[1], dtype=object),
        addresses=np.asarray(cols[2], dtype=object),
        cities=np.asarray(cols[3], dtype=object),
        states=np.asarray(cols[4], dtype=object),
        prices=np.asarray(cols[5], dtype=np.float64),
        lat=lat,
        lon=lon,
        xyz=to_unit_vectors(lat, lon),
    )
