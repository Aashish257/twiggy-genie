"""Notices when more searching cannot help, so that Genie answers instead of trying on.

Nothing here knows what users ask for. It only compares the filters and results of one turn.
"""

from decimal import Decimal, InvalidOperation
from typing import Any

SEARCH = "search_restaurants"
MENU = "get_menu"

# How many lookups in one turn may bring nothing new. After that, searches are refused. Menus
# are for one more, because a restaurant that was already found can have an alternative.
MAX_FRUITLESS = {SEARCH: 4, MENU: 5}

NOTHING = (
    "No open restaurant or dish matches all of these filters, so other words with the same"
    " filters will not help. Tell the user what is not available, and offer one alternative"
)
KNOWN = "This cannot match anything, because a wider search in this turn found nothing"
ENOUGH = "More searching will not help. Answer the user now with what you have"


class Lookups:
    """The searches and menus of one turn."""

    def __init__(self) -> None:
        self._empty: list[tuple[str, dict[str, Any]]] = []
        self._seen: set[str] = set()
        self._fruitless = 0

    def may_use(self, tool: str) -> bool:
        return self._fruitless < MAX_FRUITLESS.get(tool, self._fruitless + 1)

    @property
    def is_enough(self) -> bool:
        return not self.may_use(SEARCH)

    def is_pointless(self, tool: str, arguments: dict[str, Any]) -> bool:
        """Whether an earlier search with weaker filters has already found nothing."""
        return any(
            tool == earlier and _is_narrower(arguments, wider) for earlier, wider in self._empty
        )

    def count_fruitless(self) -> None:
        self._fruitless += 1

    def record(self, tool: str, arguments: dict[str, Any], data: dict[str, Any]) -> bool:
        """Remember a result. Return whether nothing at all matches the filters."""
        found = {row["id"] for row in data.get("restaurants", data.get("dishes", []))}
        if found <= self._seen:
            self._fruitless += 1
        self._seen |= found
        is_empty = data.get("total") == 0
        if is_empty:
            self._empty.append((tool, arguments))
        return is_empty


def _is_narrower(narrow: dict[str, Any], wide: dict[str, Any]) -> bool:
    """Whether everything that matches narrow must also match wide. If unsure, it is not."""
    try:
        return (
            all(_same_or_any(narrow.get(name), wide.get(name)) for name in ("cuisine", "diet"))
            and all(narrow.get(name) == wide.get(name) for name in ("city", "restaurant_id"))
            and _words(narrow.get("allergens")) >= _words(wide.get("allergens"))
            and _contains_words(narrow.get("q"), wide.get("q"))
            and all(
                _is_at_most(narrow.get(name), wide.get(name))
                for name in ("max_price", "max_spice", "max_eta_minutes")
            )
            and all(
                _is_at_most(wide.get(name), narrow.get(name), missing_is_any=False)
                for name in ("min_rating", "min_spice")
            )
        )
    except (InvalidOperation, TypeError, AttributeError):
        return False  # Invalid arguments, which the MCP server will refuse.


def _same_or_any(narrow: str | None, wide: str | None) -> bool:
    # Everything suits a nonveg diet, so it filters nothing.
    return not wide or wide == "nonveg" or (narrow or "").casefold() == wide.casefold()


def _words(names: list[str] | None) -> set[str]:
    return {name.casefold() for name in names or []}


def _contains_words(narrow: str | None, wide: str | None) -> bool:
    """A name that contains "biryani" also contains "biry"."""
    words = (narrow or "").casefold().split()
    return all(
        any(part in word for word in words) for part in (wide or "").casefold().split()
    )


def _is_at_most(low: Any, high: Any, *, missing_is_any: bool = True) -> bool:
    """Compare two limits, where None is no limit."""
    unlimited = high if missing_is_any else low
    if unlimited is None:
        return True
    if low is None or high is None:
        return False
    return Decimal(str(low)) <= Decimal(str(high))
