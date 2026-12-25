"""Estimates delivery times: preparation plus travel from the restaurant to the user.

    travel minutes = straight-line km * ROAD_FACTOR / SPEED_KMH * 60, rounded up

These are assumptions, not measurements. Traffic, weather and time of day are ignored.
"""

from sqlalchemy import ColumnElement, Double, Integer, case, cast, func, literal, null

from app.db.models import Dish, Profile, Restaurant

EARTH_RADIUS_KM = 6371.0
ROAD_FACTOR = 1.3  # Roads are longer than the straight line between two points.
SPEED_KMH = 20.0  # A scooter in city traffic, including stops.
# Cities in the catalog are about 20 km across. A longer distance means that the user's city
# and coordinates do not match, or that the restaurant cannot deliver to them.
MAX_DISTANCE_KM = 30.0


def distance_km(profile: Profile) -> ColumnElement[float | None]:
    """SQL for the straight-line distance to Restaurant, or NULL if it is not usable."""
    if profile.city is None or profile.latitude is None or profile.longitude is None:
        return cast(null(), Double)
    latitude = func.radians(literal(profile.latitude, Double), type_=Double)
    longitude = func.radians(literal(profile.longitude, Double), type_=Double)
    restaurant_latitude = func.radians(Restaurant.lat, type_=Double)
    restaurant_longitude = func.radians(Restaurant.lng, type_=Double)
    # The haversine formula, which gives the distance over the surface of a sphere.
    half_chord = func.power(
        func.sin((restaurant_latitude - latitude) / 2.0), 2, type_=Double
    ) + func.cos(latitude, type_=Double) * func.cos(restaurant_latitude, type_=Double) * func.power(
        func.sin((restaurant_longitude - longitude) / 2.0), 2, type_=Double
    )
    # Rounding errors can push the value just above 1, which asin() would refuse.
    distance = 2 * EARTH_RADIUS_KM * func.asin(func.sqrt(func.least(half_chord, 1.0)), type_=Double)
    is_usable = (Restaurant.city == profile.city) & (distance <= MAX_DISTANCE_KM)
    return case((is_usable, distance), else_=null())


def eta_minutes(profile: Profile) -> ColumnElement[int | None]:
    """SQL for the minutes until Dish arrives, or NULL if the distance is not usable."""
    travel = func.ceil(distance_km(profile) * ROAD_FACTOR / SPEED_KMH * 60, type_=Double)
    return Dish.prep_minutes + cast(travel, Integer)
