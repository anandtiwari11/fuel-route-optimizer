"""Load and geocode the fuel price CSV into the FuelStation table (run once).

Cleaning steps:
  1. Keep only US states/DC (the CSV also contains Canadian provinces).
  2. Deduplicate by OPIS Truckstop ID, keeping the lowest retail price.
  3. Geocode each station to its city centroid using the Census Gazetteer.
     Stations whose city cannot be resolved are skipped and counted.
"""

import csv
import time
from collections import Counter
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from routing.models import FuelStation
from routing.services.places import US_STATE_CODES, load_place_index, lookup_place


class Command(BaseCommand):
    help = "Clean, geocode and load the fuel price CSV into the database."

    def add_arguments(self, parser):
        parser.add_argument("--csv", default=str(settings.FUEL_ROUTE["FUEL_CSV_PATH"]))
        parser.add_argument("--places", default=str(settings.FUEL_ROUTE["PLACES_PATH"]))

    def handle(self, *args, **options):
        started = time.perf_counter()
        csv_path = options["csv"]
        places_path = options["places"]

        try:
            places = load_place_index(Path(places_path))
        except FileNotFoundError as exc:
            raise CommandError(f"Places file not found: {places_path}") from exc
        try:
            with open(csv_path, encoding="utf-8-sig", newline="") as fh:
                rows = list(csv.DictReader(fh))
        except FileNotFoundError as exc:
            raise CommandError(f"Fuel CSV not found: {csv_path}") from exc

        stats = Counter(raw_rows=len(rows))
        best_by_id: dict[int, dict] = {}

        for row in rows:
            state = row["State"].strip().upper()
            if state not in US_STATE_CODES:
                stats["non_us_dropped"] += 1
                continue
            price = float(row["Retail Price"])
            opis_id = int(row["OPIS Truckstop ID"])
            current = best_by_id.get(opis_id)
            if current is None:
                best_by_id[opis_id] = {"row": row, "price": price, "state": state}
                continue
            stats["duplicate_rows_merged"] += 1
            if price < current["price"]:
                best_by_id[opis_id] = {"row": row, "price": price, "state": state}

        stats["unique_us_stations"] = len(best_by_id)

        stations: list[FuelStation] = []
        for opis_id, entry in best_by_id.items():
            row = entry["row"]
            city = row["City"].strip()
            place = lookup_place(places, city, entry["state"])
            if place is None:
                stats["unresolved_city_skipped"] += 1
                continue
            stations.append(
                FuelStation(
                    opis_id=opis_id,
                    name=row["Truckstop Name"].strip(),
                    address=row["Address"].strip(),
                    city=city,
                    state=entry["state"],
                    retail_price=round(entry["price"], 4),
                    latitude=place.latitude,
                    longitude=place.longitude,
                )
            )

        with transaction.atomic():
            FuelStation.objects.all().delete()
            FuelStation.objects.bulk_create(stations, batch_size=1000)

        elapsed = time.perf_counter() - started
        stats["loaded"] = len(stations)
        self.stdout.write(self.style.SUCCESS(f"Loaded fuel stations in {elapsed:.2f}s"))
        for key in (
            "raw_rows",
            "non_us_dropped",
            "duplicate_rows_merged",
            "unique_us_stations",
            "unresolved_city_skipped",
            "loaded",
        ):
            self.stdout.write(f"  {key}: {stats[key]}")
