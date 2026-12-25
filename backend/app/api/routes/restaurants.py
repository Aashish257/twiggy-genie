from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, HTTPException, Path, Query, status
from pydantic import AfterValidator, BaseModel, ConfigDict

from app import catalog
from app.api.dependencies import CurrentUser
from app.catalog import MenuFilters, RestaurantFilters
from app.db.models import Allergen, Diet, VegType
from app.db.session import SessionDep

router = APIRouter(
    prefix="/restaurants",
    tags=["restaurants"],
    responses={status.HTTP_409_CONFLICT: {"description": "Profile incomplete"}},
)

Kilometres = Annotated[float, AfterValidator(lambda distance: round(distance, 1))]


class _Row(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class RestrictionsResponse(_Row):
    """The restrictions that were applied, both stored and requested."""

    diets: list[Diet]
    allergens: list[Allergen]


# None of these include the restaurant's description. It is untrusted text, and some contain
# instructions aimed at an AI assistant.
class RestaurantSummary(_Row):
    id: str
    name: str
    city: str
    cuisine: str
    rating: Decimal
    price_band: int
    open_hours: str
    distance_km: Kilometres | None


class RestaurantResult(RestaurantSummary):
    matching_dishes: int
    lowest_price: Decimal
    fastest_eta_minutes: int | None


class MenuRestaurant(RestaurantSummary):
    is_open: bool


class DishResult(_Row):
    id: str
    name: str
    veg_type: VegType
    jain_friendly: bool
    spice_level: int
    allergens: list[Allergen]
    price: Decimal
    prep_minutes: int
    rating: Decimal
    eta_minutes: int | None


class PageResponse(BaseModel):
    restrictions: RestrictionsResponse
    total: int
    limit: int
    offset: int


class RestaurantPage(PageResponse):
    restaurants: list[RestaurantResult]


class MenuPage(PageResponse):
    restaurant: MenuRestaurant
    dishes: list[DishResult]


@router.get("")
def search_restaurants(
    filters: Annotated[RestaurantFilters, Query()], user: CurrentUser, session: SessionDep
) -> RestaurantPage:
    page = catalog.search_restaurants(session, user.id, filters)
    return RestaurantPage(
        restrictions=RestrictionsResponse.model_validate(page.restrictions),
        total=page.total,
        limit=filters.limit,
        offset=filters.offset,
        restaurants=[RestaurantResult.model_validate(row) for row in page.rows],
    )


@router.get(
    "/{restaurant_id}/menu",
    responses={status.HTTP_404_NOT_FOUND: {"description": "Restaurant not found"}},
)
def get_menu(
    restaurant_id: Annotated[str, Path(pattern="^R[0-9]{3}$")],
    filters: Annotated[MenuFilters, Query()],
    user: CurrentUser,
    session: SessionDep,
) -> MenuPage:
    result = catalog.get_menu(session, user.id, restaurant_id, filters)
    if result is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Restaurant not found")
    restaurant, page = result
    return MenuPage(
        restaurant=MenuRestaurant.model_validate(restaurant),
        restrictions=RestrictionsResponse.model_validate(page.restrictions),
        total=page.total,
        limit=filters.limit,
        offset=filters.offset,
        dishes=[DishResult.model_validate(row) for row in page.rows],
    )
