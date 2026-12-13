# Fuel Route Optimizer

A Django REST API that takes a **start** and **finish** location inside the USA and returns:

- the driving **route** (distance, duration, GeoJSON polyline),
- the **cost-optimal fuel stops** along it (500-mile range, 10 MPG),
- the **total fuel cost**, and
- an interactive **map** of the route and stops.

## Quick start

Requires Python 3.12+ (developed on 3.14) and an internet connection for the routing API.

```bash
./start.sh
```

That single command creates the virtualenv (if needed), installs dependencies, runs migrations, loads fuel stations on first run (~2 s), and starts the server at `http://127.0.0.1:8000/`.

Manual steps (equivalent):

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python manage.py migrate
python manage.py load_fuel_stations   # one-time: clean, geocode and load the price CSV (~2 s)
python manage.py runserver
```

Run the tests:

```bash
source .venv/bin/activate   # or: .venv/bin/python manage.py test routing
python manage.py test routing
```

## API

### `POST /api/v1/route/`

```bash
curl -X POST http://127.0.0.1:8000/api/v1/route/ \
  -H "Content-Type: application/json" \
  -d '{"start": "New York, NY", "finish": "Los Angeles, CA"}'
```

Response (abridged):

```json
{
  "result_id": "876cb48c...",
  "route": {"distance_miles": 2810.49, "duration_minutes": 3015.4, "provider": "osrm"},
  "fuel_stops": [
    {"order": 1, "name": "SHEETZ #639", "city": "Youngstown", "state": "OH",
     "milepost_miles": 396.14, "detour_miles": 3.78, "price_per_gallon": 3.059,
     "gallons_purchased": 6.16, "cost_usd": 18.83}
  ],
  "fuel_summary": {
    "total_gallons_consumed": 281.05,
    "total_gallons_purchased": 231.05,
    "total_fuel_cost_usd": 698.66,
    "assumptions": ["..."]
  },
  "geojson": {"type": "FeatureCollection", "features": ["..."]},
  "meta": {"external_api_calls": 1, "route_cache_hit": false, "corridor_miles_used": 10.0,
           "candidate_stations": 444, "timings_ms": {"routing_ms": 1510.14, "total_ms": 2490.46}},
  "links": {"self": "/api/v1/route/<id>/", "map": "/api/v1/route/<id>/map/"}
}
```

Locations accept `"City, ST"`, `"City, State Name"`, or any address or ZIP code. Anything that is not a US location returns `400`.

### Viewing the route map

Every `POST /api/v1/route/` response includes a `map_url` near the top of the JSON.

| Where | What you see |
| --- | --- |
| **Browser:** open `map_url` | Full interactive USA map: route line, start/finish pins, clickable fuel stops with price, gallons, and cost. |
| **Postman → Visualize tab** (after sending the request) | The same interactive map, rendered by the collection's visualizer script. |
| **Postman → Preview tab** | A static SVG of the route, stops, and pins, with no street map (Preview disables JavaScript). |

The browser view is the reference. Postman's Visualize tab needs the latest `postman_collection.json` imported.

### Other endpoints

| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/api/v1/route/<result_id>/` | Re-fetch a computed plan (kept for 1 hour). |
| `GET` | `/api/v1/route/<result_id>/map/` | Interactive Leaflet + OpenStreetMap page. |

### Errors

| Status | Code | When |
| --- | --- | --- |
| 400 | `invalid_location` | Start or finish is not a US location. |
| 400 | (validation) | Missing fields, or start equals finish. |
| 422 | `infeasible_route` | A stretch with no fuel station within 50 miles of the route. |
| 502 | `routing_unavailable` | The routing provider failed. |
| 503 | `data_not_loaded` | `load_fuel_stations` has not been run. |

## How it works

```
POST /route/
  1. Geocode start and finish        offline Census gazetteer (0 calls), Nominatim only as fallback
  2. Fetch the route                 exactly 1 HTTP call to OSRM (or OpenRouteService)   [cached 24h]
  3. Find stations near the route    KD-tree over route vertices, one vectorized query
                                     -> each station gets a milepost and a detour distance
  4. Choose optimal fuel stops       O(n) min-cost refueling algorithm
  5. Build response + GeoJSON        map endpoint renders the same result
```

### Data preparation (one-time, `load_fuel_stations`)

- Keep only the 50 states and DC. The CSV also contains Canadian provinces, which are dropped (620 rows).
- Deduplicate by `OPIS Truckstop ID`, keeping the lowest retail price (905 duplicate rows merged).
- Geocode each station to its city centroid using the Census Gazetteer 2024 (no API key, no per-station network calls). Stations whose city cannot be matched are skipped and reported (353 of 6,626 unique stations).

Result: **6,273 stations** loaded in about 2 s.

### Fuel optimization

Vehicle starts with a full 500-mile tank. At each station `i`:

1. If the destination is reachable on the current fuel, stop. Buying more is pointless.
2. If a strictly cheaper station `j` is within 500 miles, buy only enough to reach `j`.
3. If the destination is within 500 miles, buy only enough to reach it.
4. Otherwise, fill the tank here (no cheaper fuel is reachable), then drive to the cheapest station within range.

This is the standard optimal "gas station" greedy with a cheaper-station lookahead. It is verified in `routing/tests/test_optimizer.py` against an exhaustive dynamic program on 400 random instances.

### Corridor widening

The corridor starts at 10 miles from the route. It widens to 25 and then 50 miles only when no feasible plan exists, which keeps results precise in dense areas and still handles sparse regions.

## Assumptions (please review)

- **Starting tank is full (500 miles) and free.** The cost reported is the fuel bought at stops on the route. A trip under 500 miles therefore needs no stops and costs $0. The alternative, paying for every gallon of the trip, needs a price at the start point that the dataset does not contain.
- **Fuel price** for each stop is the lowest retail price in the dataset for that truck stop.
- **Stations are placed at their city centroid**, because the dataset has no coordinates. Stop locations are approximate. The 10-mile corridor absorbs most of this error.
- **Routing provider**: the public OSRM demo server (no key, best-effort availability). Set `ROUTING_PROVIDER=ors` and `ORS_API_KEY` to use OpenRouteService instead.
- Alaska and Hawaii have no road connection to the continental network, so routes there return `502`.

## Performance

Measured locally, with the live routing API:

| Request | Time | External calls |
| --- | --- | --- |
| New York, NY → Los Angeles, CA (2,810 mi), first call | ~2.5 s | 1 |
| Same request, repeated | ~140 ms | 0 |
| Dallas, TX → Denver, CO (779 mi), first call | ~0.9 s | 1 |

Most of the first-call time is the public routing server's latency. The station search and optimization take about 10–70 ms. The gazetteer parses once (~0.4 s) on the first geocode after startup.

## Project layout

```
config/                    settings, root URLs
routing/
  models.py                FuelStation
  serializers.py           request validation
  views.py                 API views (create, fetch, map)
  urls.py
  services/
    optimizer.py           min-cost refueling algorithm (pure, no I/O)
    corridor.py            KD-tree corridor search
    geo.py                 haversine, unit-sphere vectors, mileposts
    stations.py            in-memory station index (loaded once per process)
    places.py              offline US place lookup and city/state parsing
    geocoder.py            gazetteer first, Nominatim fallback
    router.py              OSRM / ORS adapters with caching
    planner.py             orchestrates one trip plan
  management/commands/load_fuel_stations.py
  templates/routing/map.html
  tests/                   optimizer (incl. brute-force check), API, geocoder
data/
  fuel-prices-for-be-assessment.csv    provided price list
  us_places.tsv                        US Census Gazetteer 2024 (places), trimmed to US rows
postman_collection.json    import into Postman; map renders in the Visualize tab
```

## Data sources

- Fuel prices: `fuel-prices-for-be-assessment.csv` (provided).
- Places: [US Census Bureau Gazetteer Files, 2024 national places](https://www2.census.gov/geo/docs/maps-data/data/gazetteer/2024_Gazetteer/2024_Gaz_place_national.zip). Trimmed to US states and the five columns used.
- Routing: [OSRM](https://project-osrm.org/) public demo API, or [OpenRouteService](https://openrouteservice.org/).
- Map tiles: OpenStreetMap, via Leaflet.

## Configuration

| Variable | Default | Purpose |
| --- | --- | --- |
| `ROUTING_PROVIDER` | `osrm` | `osrm` or `ors` |
| `OSRM_BASE_URL` | `https://router.project-osrm.org` | Point at a self-hosted OSRM for production |
| `ORS_API_KEY` | (empty) | Required when `ROUTING_PROVIDER=ors` |
| `DJANGO_SECRET_KEY` | dev value | Set in production |
| `DJANGO_DEBUG` | `1` | Set to `0` in production |
| `DJANGO_ALLOWED_HOSTS` | `*` | Comma-separated hosts |
