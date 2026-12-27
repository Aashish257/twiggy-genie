"""Reasons for refusing a change to a cart or an order."""

from enum import StrEnum


class Code(StrEnum):
    """Fixed names that programs can act on. The message beside them is for people."""

    INVALID_ARGUMENTS = "invalid_arguments"
    PROFILE_INCOMPLETE = "profile_incomplete"

    RESTAURANT_NOT_FOUND = "restaurant_not_found"
    DISH_NOT_FOUND = "dish_not_found"
    NOT_IN_CART = "not_in_cart"
    DISH_NOT_ALLOWED = "dish_not_allowed"
    RESTAURANT_CLOSED = "restaurant_closed"
    DIFFERENT_RESTAURANT = "different_restaurant"
    QUANTITY_LIMIT = "quantity_limit"
    OVER_BUDGET = "over_budget"

    CART_EMPTY = "cart_empty"
    NOT_DELIVERABLE = "not_deliverable"
    CONFIRMATION_NOT_FOUND = "confirmation_not_found"
    CONFIRMATION_EXPIRED = "confirmation_expired"
    CONFIRMATION_STALE = "confirmation_stale"

    ORDER_NOT_FOUND = "order_not_found"
    ORDER_NOT_CANCELLABLE = "order_not_cancellable"

    # From Genie, not from the services.
    CONVERSATION_NOT_FOUND = "conversation_not_found"
    CONVERSATION_BUSY = "conversation_busy"
    CONVERSATION_FULL = "conversation_full"
    TURN_NOT_FOUND = "turn_not_found"
    MESSAGE_ID_REUSED = "message_id_reused"
    APPROVAL_REQUIRED = "approval_required"
    ALLERGY_NOT_VERIFIABLE = "allergy_not_verifiable"
    LIMIT_NOT_MET = "limit_not_met"  # A delivery time or spice level from the conversation.
    DISH_NOT_SEEN = "dish_not_seen"
    REPEATED_CALL = "repeated_call"
    TOO_MANY_CALLS = "too_many_calls"
    TOOL_FAILED = "tool_failed"
    TOOL_NOT_RUN = "tool_not_run"


class RefusedError(Exception):
    """The request was refused, and nothing has changed."""

    def __init__(self, code: Code, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
