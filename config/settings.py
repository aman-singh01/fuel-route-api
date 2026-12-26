import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent

DEBUG = os.environ.get("DJANGO_DEBUG", "1") == "1"
SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "dev-only-key" if DEBUG else "")
ALLOWED_HOSTS = os.environ.get("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1").split(",")

INSTALLED_APPS = ["planner"]
MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.middleware.gzip.GZipMiddleware",
    "django.middleware.common.CommonMiddleware",
]
ROOT_URLCONF = "config.urls"
TEMPLATES = [
    {"BACKEND": "django.template.backends.django.DjangoTemplates", "APP_DIRS": True}
]
WSGI_APPLICATION = "config.wsgi.application"
DATABASES = {}  # Station data is read-only and small, so it lives in memory.
CACHES = {
    "default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"},
    # Answers from the free APIs, on disk so that they outlive restarts and outages.
    "external": {
        "BACKEND": "django.core.cache.backends.filebased.FileBasedCache",
        "LOCATION": BASE_DIR / ".cache",
        "TIMEOUT": 30 * 24 * 60 * 60,
        "OPTIONS": {"MAX_ENTRIES": 2000},
    },
}
USE_TZ = True

# OpenStreetMap tiles are refused without a Referer header.
SECURE_REFERRER_POLICY = "strict-origin-when-cross-origin"

OSRM_URL = os.environ.get("OSRM_URL", "https://router.project-osrm.org")
# Used only if OSRM fails. Runs on a different server; takes trips up to about 930 miles.
VALHALLA_URL = os.environ.get("VALHALLA_URL", "https://valhalla1.openstreetmap.de")
NOMINATIM_URL = os.environ.get("NOMINATIM_URL", "https://nominatim.openstreetmap.org")
HTTP_TIMEOUT_SECONDS = 8
PLAN_CACHE_SECONDS = 24 * 60 * 60

VEHICLE_RANGE_MILES = 500
# Kept in the tank for leaving the route and for approximate station locations.
# It is given up only when a trip is impossible otherwise.
RANGE_RESERVE_MILES = 25
VEHICLE_MPG = 10
# How far from the route a station may be, if its real location is known and if
# only its town is. The wide corridor is used when a trip is impossible otherwise.
STATION_CORRIDOR_MILES = 3
TOWN_CORRIDOR_MILES = 5
WIDE_CORRIDOR_MILES = 10
# The first fill-up may be anywhere in the opening stretch of the trip.
DEPARTURE_ZONE_MILES = 30
# If the first listed station is further than this, the first fill-up is estimated.
MAX_MILES_TO_FIRST_STATION = 100
# A stop that saves less than this is not worth making. Callers can override it.
MIN_STOP_SAVING_USD = 2.0
