import sys

from django.apps import AppConfig

_SKIP_COMMANDS = {"migrate", "makemigrations", "load_fuel_stations", "test", "check", "shell", "collectstatic"}


class RoutingConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "routing"

    def ready(self) -> None:
        if any(cmd in sys.argv for cmd in _SKIP_COMMANDS):
            return
        from routing.services.geocoder import _get_places_index
        from routing.services.stations import get_station_store

        try:
            _get_places_index()
            get_station_store()
        except Exception:
            # DB may not be migrated or loaded yet on first boot.
            pass
