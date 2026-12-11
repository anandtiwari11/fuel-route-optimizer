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
        cache.set(RESULT_KEY.format(result_id), result, settings.FUEL_ROUTE["RESULT_CACHE_SECONDS"])
        result["result_id"] = result_id
        result["links"] = {
            "self": f"/api/v1/route/{result_id}/",
            "map": f"/api/v1/route/{result_id}/map/",
        }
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
        return render(request, "routing/map.html", {"result": result})


def _load_result(result_id: str) -> dict:
    result = cache.get(RESULT_KEY.format(result_id))
    if result is None:
        raise Http404("Route result not found or expired. Create it again with POST /api/v1/route/.")
    return result


def _error(http_status: int, code: str, message: str) -> Response:
    return Response({"error": {"code": code, "message": message}}, status=http_status)
