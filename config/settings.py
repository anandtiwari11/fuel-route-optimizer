"""Django settings for the fuel route optimizer."""

import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent

SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "dev-only-insecure-key-change-me")
DEBUG = os.environ.get("DJANGO_DEBUG", "1") == "1"
ALLOWED_HOSTS = [h for h in os.environ.get("DJANGO_ALLOWED_HOSTS", "*").split(",") if h]

INSTALLED_APPS = [
    "django.contrib.contenttypes",
    "django.contrib.staticfiles",
    "rest_framework",
    "routing",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.middleware.common.CommonMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {"context_processors": []},
    },
]

WSGI_APPLICATION = "config.wsgi.application"

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": BASE_DIR / "db.sqlite3",
    }
}

CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.filebased.FileBasedCache",
        "LOCATION": BASE_DIR / ".cache",
        "OPTIONS": {"MAX_ENTRIES": 500},
    }
}

STATIC_URL = "static/"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": [],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.AllowAny"],
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
    "UNAUTHENTICATED_USER": None,
}

# ---------------------------------------------------------------------------
# Domain configuration
# ---------------------------------------------------------------------------
FUEL_ROUTE = {
    "MAX_RANGE_MILES": 500.0,
    "MPG": 10.0,
    # Corridor half-width (miles) to search for stations. Widened step by step
    # only when the route cannot be fueled with the narrower corridor.
    "CORRIDOR_MILES_STEPS": [10.0, 25.0, 50.0],
    # "osrm" (default, no key) or "ors" (requires ORS_API_KEY).
    "ROUTING_PROVIDER": os.environ.get("ROUTING_PROVIDER", "osrm"),
    "OSRM_BASE_URL": os.environ.get("OSRM_BASE_URL", "https://router.project-osrm.org"),
    "ORS_API_KEY": os.environ.get("ORS_API_KEY", ""),
    "NOMINATIM_URL": "https://nominatim.openstreetmap.org/search",
    "HTTP_USER_AGENT": "fuel-route-optimizer/1.0 (backend assessment)",
    "HTTP_TIMEOUT_SECONDS": 10,
    "ROUTE_CACHE_SECONDS": 24 * 3600,
    "RESULT_CACHE_SECONDS": 3600,
    "FUEL_CSV_PATH": BASE_DIR / "data" / "fuel-prices-for-be-assessment.csv",
    "PLACES_PATH": BASE_DIR / "data" / "us_places.tsv",
}
