import numpy as np

EARTH_RADIUS_MILES = 3958.8


def haversine_miles(lat1, lng1, lat2, lng2):
    """Great-circle distance; accepts scalars or broadcastable arrays."""
    lat1, lng1, lat2, lng2 = (np.radians(v) for v in (lat1, lng1, lat2, lng2))
    a = (
        np.sin((lat2 - lat1) / 2) ** 2
        + np.cos(lat1) * np.cos(lat2) * np.sin((lng2 - lng1) / 2) ** 2
    )
    return 2 * EARTH_RADIUS_MILES * np.arcsin(np.sqrt(np.clip(a, 0, 1)))


def unit_vectors(lats, lngs):
    """Points on the unit sphere, one row of (x, y, z) each."""
    lats, lngs = np.radians(lats), np.radians(lngs)
    return np.column_stack(
        (np.cos(lats) * np.cos(lngs), np.cos(lats) * np.sin(lngs), np.sin(lats))
    )
