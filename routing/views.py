import uuid

from django.conf import settings
from django.core.cache import cache
from django.core.exceptions import ImproperlyConfigured
from django.http import Http404
from django.shortcuts import render
from rest_framework import status
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from routing.serializers import RoutePlanRequestSerializer
from routing.services.geocoder import GeocodingError
from routing.services.planner import TripPlanningError, plan_trip
from routing.services.router import RoutingError

RESULT_KEY = "trip-result:{}"


class RoutePlanView(APIView):
    """POST /api/v1/route/ : plan a trip with cost-optimal fuel stops."""

    def post(self, request: Request) -> Response:
        serializer = RoutePlanRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        try:
            result = plan_trip(data["start"], data["finish"])
        except GeocodingError as exc:
            return _error(status.HTTP_400_BAD_REQUEST, "invalid_location", str(exc))
        except RoutingError as exc:
            return _error(status.HTTP_502_BAD_GATEWAY, "routing_unavailable", str(exc))
        except TripPlanningError as exc:
            return _error(status.HTTP_422_UNPROCESSABLE_ENTITY, "infeasible_route", str(exc))
        except ImproperlyConfigured as exc:
            return _error(status.HTTP_503_SERVICE_UNAVAILABLE, "data_not_loaded", str(exc))

        result_id = uuid.uuid4().hex
        self_url = request.build_absolute_uri(f"/api/v1/route/{result_id}/")
        map_url = request.build_absolute_uri(f"/api/v1/route/{result_id}/map/")
        result = {
            "result_id": result_id,
            "map_url": map_url,
            "links": {
                "self": self_url,
                "map": map_url,
            },
            **result,
        }
        cache.set(RESULT_KEY.format(result_id), result, settings.FUEL_ROUTE["RESULT_CACHE_SECONDS"])
        return Response(result, status=status.HTTP_200_OK)


class RoutePlanDetailView(APIView):
    """GET /api/v1/route/<id>/ : re-fetch a previously computed plan."""

    def get(self, request: Request, result_id: str) -> Response:
        result = _load_result(result_id)
        return Response(result)


class RoutePlanMapView(APIView):
    """GET /api/v1/route/<id>/map/ : interactive Leaflet map of the plan."""

    def get(self, request: Request, result_id: str):
        result = _load_result(result_id)
        return render(
            request,
            "routing/map.html",
            {"result": result, "svg_preview": _build_svg_preview(result)},
        )


def _build_svg_preview(result: dict) -> str:
    """Zero-JS SVG fallback so Postman's Preview tab (which blocks JS) still shows the route."""
    features = result.get("geojson", {}).get("features", [])
    route_feat = next((f for f in features if f.get("properties", {}).get("kind") == "route"), None)
    coords = route_feat["geometry"]["coordinates"] if route_feat else []
    if not coords:
        return ""
    lons = [c[0] for c in coords]
    lats = [c[1] for c in coords]
    min_lon, max_lon = min(lons), max(lons)
    min_lat, max_lat = min(lats), max(lats)
    w, h, pad = 800.0, 500.0, 40.0
    scale = min((w - 2 * pad) / max(max_lon - min_lon, 0.01), (h - 2 * pad) / max(max_lat - min_lat, 0.01))
    ox = (w - (max_lon - min_lon) * scale) / 2.0
    oy = (h - (max_lat - min_lat) * scale) / 2.0

    def px(lon: float, lat: float) -> tuple[float, float]:
        return ox + (lon - min_lon) * scale, h - (oy + (lat - min_lat) * scale)

    pts = " ".join(f"{px(c[0], c[1])[0]:.1f},{px(c[0], c[1])[1]:.1f}" for c in coords)
    parts = [
        f'<svg viewBox="0 0 {w:.0f} {h:.0f}" style="width:100%;height:100%;background:#f8fafc;display:block">',
        f'<polyline fill="none" stroke="#1f6feb" stroke-width="4" stroke-linecap="round" points="{pts}"/>',
    ]
    for stop in result.get("fuel_stops", []):
        x, y = px(stop["longitude"], stop["latitude"])
        parts.append(
            f'<circle cx="{x:.1f}" cy="{y:.1f}" r="6" fill="#f97316" stroke="#1e293b" stroke-width="1.5"/>'
        )
    sx, sy = px(result["start"]["longitude"], result["start"]["latitude"])
    fx, fy = px(result["finish"]["longitude"], result["finish"]["latitude"])
    parts.append(f'<circle cx="{sx:.1f}" cy="{sy:.1f}" r="9" fill="#16a34a" stroke="#fff" stroke-width="2"/>')
    parts.append(f'<circle cx="{fx:.1f}" cy="{fy:.1f}" r="9" fill="#dc2626" stroke="#fff" stroke-width="2"/>')
    parts.append("</svg>")
    return "".join(parts)


def _load_result(result_id: str) -> dict:
    result = cache.get(RESULT_KEY.format(result_id))
    if result is None:
        raise Http404("Route result not found or expired. Create it again with POST /api/v1/route/.")
    return result


def _error(http_status: int, code: str, message: str) -> Response:
    return Response({"error": {"code": code, "message": message}}, status=http_status)
