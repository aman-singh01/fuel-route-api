import os

from django.core.wsgi import get_wsgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

application = get_wsgi_application()

# Load the data now, so that the first request does not pay for it.
from planner import geocoding, stations  # noqa: E402

geocoding.warm_up()
stations.all_stations()
