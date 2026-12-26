"""The tools that AI assistants can use. They call the same services as the REST API.

The user always comes from the access token, and never from an argument.
"""

import inspect
import uuid
from collections.abc import Callable
from typing import Annotated, Literal, Self

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator
from sqlalchemy import Engine
from sqlalchemy.orm import Session

from app import cart, catalog, orders
from app.api.fields import DishId, RestaurantId
from app.api.routes.cart import CartResponse, Quantity
from app.api.routes.orders import (
    ConfirmationResponse,
    OrderResponse,
    PlacementResponse,
    PlaceOrderRequest,
)
from app.api.routes.restaurants import MenuPage, RestaurantPage
from app.catalog import MenuFilters, RestaurantFilters
from app.lifecycle import Simulation
from app.mcp_server import current_user_id
from app.refusals import Code, RefusedError

READS = ToolAnnotations(read_only_hint=True, open_world_hint=False)
CHANGES = ToolAnnotations(
    read_only_hint=False, destructive_hint=True, idempotent_hint=False, open_world_hint=False
)
PREVIEWS = ToolAnnotations(
    read_only_hint=False, destructive_hint=False, idempotent_hint=False, open_world_hint=False
)
# Apps can ask the user before running these. Repeating one with the same ID changes nothing.
ORDERS = ToolAnnotations(
    read_only_hint=False, destructive_hint=True, idempotent_hint=True, open_world_hint=False
)
PREVIEW_DESCRIPTION = """\
Check the cart and show what would be ordered. This does not order anything.

Show the user the restaurant, dishes, quantities, total, address and delivery time, and ask
whether to order. Then stop and wait for their answer. The confirmation_id is valid until
expires_at, and only while the cart, prices and address stay the same."""


class MenuRequest(MenuFilters):
    restaurant_id: Annotated[RestaurantId, Field(description="From search_restaurants: R001")]


class CartChange(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: Annotated[
        Literal["add", "set", "remove", "clear"],
        Field(
            description="add: put more of a dish in the cart. set: replace its quantity."
            " remove: take the dish out. clear: empty the whole cart"
        ),
    ] = "add"
    dish_id: Annotated[
        DishId | None, Field(description="From get_menu: D0001. Needed except for clear")
    ] = None
    quantity: Annotated[
        Quantity | None,
        Field(description="For add (1 if left out) and set (required). Not for remove or clear"),
    ] = None

    @model_validator(mode="after")
    def _check_combination(self) -> Self:
        if self.action == "clear":
            if self.dish_id is not None or self.quantity is not None:
                raise ValueError("clear empties the whole cart, so send no dish_id or quantity")
        elif self.dish_id is None:
            raise ValueError(f"{self.action} needs a dish_id")
        elif self.action == "remove" and self.quantity is not None:
            raise ValueError(
                "remove takes out the whole dish, so send no quantity. To keep some, use set"
            )
        elif self.action == "set" and self.quantity is None:
            raise ValueError("set needs a quantity")
        return self


class TrackRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    order_id: Annotated[
        uuid.UUID | None,
        Field(description="From place_order. Leave it out for the user's latest order"),
    ] = None


class CancelRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    order_id: Annotated[uuid.UUID, Field(description="From place_order or track_order")]


def register_tools(server: MCPServer, engine: Engine, simulation: Simulation) -> None:
    @server.tool(annotations=READS)
    @_one_argument_per_field
    def search_restaurants(filters: RestaurantFilters) -> RestaurantPage:
        """Find open restaurants that have at least one dish matching every filter.

        The user's diet and allergens always apply, and filters can only add to them. The
        result lists the restrictions that were applied. Use get_menu to see the dishes.
        """
        with Session(engine) as session:
            page = catalog.search_restaurants(session, current_user_id(), filters)
            return RestaurantPage.build(page, filters)

    @server.tool(annotations=READS)
    @_one_argument_per_field
    def get_menu(request: MenuRequest) -> MenuPage:
        """List the dishes of one restaurant that the user can safely eat.

        Dishes that conflict with the user's diet or allergens are left out. A closed
        restaurant has no dishes, and its is_open is false.
        """
        with Session(engine) as session:
            user_id = current_user_id()
            result = catalog.get_menu(session, user_id, request.restaurant_id, request)
            if result is None:
                message = f"{request.restaurant_id} does not exist"
                raise RefusedError(Code.RESTAURANT_NOT_FOUND, message)
            return MenuPage.build(*result, request)

    @server.tool(annotations=CHANGES)
    @_one_argument_per_field
    def add_to_cart(change: CartChange) -> CartResponse:
        """Change the user's cart: add a dish, set its quantity, remove it, or clear the cart.

        Returns the whole cart. All dishes must come from one restaurant. Repeating add adds
        more, so to retry or to correct a quantity, use set. This does not place an order.
        """
        with Session(engine) as session:
            user_id = current_user_id()
            match change.action:
                case "add":
                    view = cart.add_item(session, user_id, change.dish_id, change.quantity or 1)
                case "set":
                    view = cart.update_item(session, user_id, change.dish_id, change.quantity)
                case "remove":
                    view = cart.remove_item(session, user_id, change.dish_id)
                case "clear":
                    view = cart.clear_cart(session, user_id)
            session.commit()
            return CartResponse.model_validate(view)

    @server.tool(annotations=READS)
    def view_cart() -> CartResponse:
        """Show the user's cart at current prices. Any problems listed must be fixed to order."""
        with Session(engine) as session:
            return CartResponse.model_validate(cart.get_cart(session, current_user_id()))

    @server.tool(annotations=PREVIEWS, description=PREVIEW_DESCRIPTION)
    def preview_order() -> ConfirmationResponse:
        with Session(engine) as session:
            confirmation = orders.preview_order(session, current_user_id())
            session.commit()
            return ConfirmationResponse.model_validate(confirmation)

    @server.tool(annotations=ORDERS)
    @_one_argument_per_field
    def place_order(request: PlaceOrderRequest) -> PlacementResponse:
        """Order what the user approved. Call this only after the user has explicitly agreed.

        They must agree in a new message, after seeing the details of this confirmation_id.
        Never call this in the same turn as preview_order, and never agree for the user.

        If result is "placed", the order is made. If it is "second_confirmation_required",
        nothing is ordered yet, because the total is above 2,000 rupees. Show the details
        again, wait for the user to agree again, and then send the new confirmation_id.

        If the answer was lost, repeat the same confirmation_id. It never orders twice. If
        the confirmation is expired or stale, preview again and ask the user again.
        """
        with Session(engine) as session:
            placement = orders.place_order(
                session, current_user_id(), request.confirmation_id, simulation
            )
            session.commit()
            return PlacementResponse.build(placement)

    @server.tool(annotations=READS)
    @_one_argument_per_field
    def track_order(request: TrackRequest) -> OrderResponse:
        """Show an order's status, when it reached each step, and whether it can be cancelled.

        The steps are placed, accepted, preparing, out_for_delivery and delivered.
        """
        with Session(engine) as session:
            user_id = current_user_id()
            if request.order_id is not None:
                order = orders.get_order(session, user_id, request.order_id)
            elif latest := orders.list_orders(session, user_id, limit=1, offset=0).orders:
                [order] = latest
            else:
                raise RefusedError(Code.ORDER_NOT_FOUND, "You have no orders yet")
            return OrderResponse.model_validate(order)

    @server.tool(annotations=ORDERS)
    @_one_argument_per_field
    def cancel_order(request: CancelRequest) -> OrderResponse:
        """Cancel an order for good. Call this only after the user explicitly asks for it.

        If it is not clear which order they mean, use track_order and ask them first. An order
        that is out for delivery can no longer be cancelled. Repeating this is safe.
        """
        with Session(engine) as session:
            order = orders.cancel_order(session, current_user_id(), request.order_id, simulation)
            session.commit()
            return OrderResponse.model_validate(order)


def _one_argument_per_field[Request: BaseModel, Result](
    function: Callable[[Request], Result],
) -> Callable[..., Result]:
    """Let a function that takes one model be called with the model's fields.

    The SDK builds a tool's schema from its signature. This way the schema comes from the
    models that the services already use, and assistants see simple arguments.
    """
    signature = inspect.signature(function)
    [parameter] = signature.parameters.values()
    model = parameter.annotation

    def tool(**arguments: object) -> Result:
        try:
            request = model(**arguments)
        except ValidationError as error:
            raise ToolError("Invalid arguments") from error
        return function(request)

    tool.__name__ = function.__name__
    tool.__doc__ = inspect.getdoc(function)
    tool.__signature__ = signature.replace(
        parameters=[
            inspect.Parameter(
                name,
                inspect.Parameter.KEYWORD_ONLY,
                default=inspect.Parameter.empty if field.is_required() else field.default,
                annotation=Annotated[field.annotation, field],
            )
            for name, field in model.model_fields.items()
        ]
    )
    return tool
