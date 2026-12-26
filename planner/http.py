import requests

# One session, so that connections to the free APIs are reused between requests.
session = requests.Session()
session.headers["User-Agent"] = "fuel-route-api/1.0"
