"""Finds spending limits and allergies in what the user writes, without a model.

It reads only clear phrases. What it misses, the model can still send as a filter.
"""

import re
from dataclasses import dataclass, field
from decimal import Decimal

from pydantic import TypeAdapter, ValidationError

from app.api.fields import Budget
from app.core.vocabulary import parse_allergen
from app.db.models import Allergen

_budget = TypeAdapter(Budget)


@dataclass(frozen=True)
class StatedLimits:
    max_total: Decimal | None = None
    max_price: Decimal | None = None  # For one dish.
    removes_limits: bool = False
    allergens: set[Allergen] = field(default_factory=set)
    has_unknown_allergy: bool = False  # Such as sesame, which the catalog does not record.


_AMOUNT = r"(?:₹|rs\.?|inr)?\s*(?P<amount>\d[\d,]*(?:\.\d+)?)(?P<thousands>\s?k\b)?"
# Not "under 30 minutes" and the like. The first part stops "300" from being read as "30".
_NOT_MONEY = (
    r"(?![\d.,]*\d)(?!\s*(?:-\s*)?(?:min|hour|hr|km|kilomet|star|spic|cal|kcal|people|person"
    r"|dish|item|piece|plate|%))"
)
_LIMIT = re.compile(
    r"\b(?:under|below|within|up\s?to|at most|max(?:imum)?(?: of)?|less than|cheaper than"
    r"|(?:no|not) more than|budget(?: is| of| to|:)?(?: now)?)\s*" + _AMOUNT + _NOT_MONEY
)
_EACH = re.compile(r"\s*(?:rupees|rs\.?|inr|/-)?\s*(?:each|per|a (?:dish|plate|piece)|apiece)\b")
_NO_LIMIT = re.compile(
    r"\b(?:no|remove|forget|ignore|drop)(?: (?:the|my|any))? (?:budget|price limit|limit)\b"
)

_WORDS = r"(?P<words>[a-z][a-z ,/&-]*)"
_ALLERGY = re.compile(
    r"(?<!not )\b(?:allergic to|allergy to|allergies:?|intolerant to|(?:can't|cannot|can not)"
    r" (?:eat|have)|avoid)\s+" + _WORDS
)
# Only the names of allergens. "No paneer" can be a matter of taste, not of all dairy.
_NAMES = r"(?:dairy|eggs?|gluten|peanuts?|shellfish|soya?|tree[ -]?nuts?|nuts?)"
_WITHOUT = re.compile(rf"\b(?:no|without)\s+(?P<words>{_NAMES}(?:\s*(?:,|or|and|&)\s*{_NAMES})*)\b")
_FREE = re.compile(rf"\b(?P<words>{_NAMES})[ -]free\b")
_NAMED_ALLERGY = re.compile(
    rf"(?<!no )\b(?P<words>{_NAMES}|lactose|milk|wheat) (?:allergy|intoleran)"
)


def read_limits(text: str) -> StatedLimits:
    text = text.lower().replace("’", "'")
    max_total = max_price = None
    for match in _LIMIT.finditer(text):  # The last one wins, as in "under 300, no, under 400".
        amount = _read_amount(match)
        if amount is not None and _EACH.match(text, match.end()):
            max_price = amount
        elif amount is not None:
            max_total = amount
    allergens = {
        allergen
        for pattern in (_ALLERGY, _WITHOUT, _FREE, _NAMED_ALLERGY)
        for match in pattern.finditer(text)
        for allergen in _read_allergens(match["words"])
    }
    return StatedLimits(
        max_total=max_total,
        max_price=max_price,
        removes_limits=bool(_NO_LIMIT.search(text)),
        allergens=allergens,
        has_unknown_allergy=any(
            match.group().startswith(("allerg", "intolerant"))
            and not _read_allergens(match["words"])
            for match in _ALLERGY.finditer(text)
        ),
    )


def _read_amount(match: re.Match[str]) -> Decimal | None:
    amount = Decimal(match["amount"].replace(",", ""))
    try:
        return _budget.validate_python(amount * 1000 if match["thousands"] else amount)
    except ValidationError:
        return None


def _read_allergens(words: str) -> set[Allergen]:
    """Read "peanuts, soy and milk", and skip what is not an allergen."""
    found: set[Allergen] = set()
    for part in re.split(r"\s*(?:,|/|&|\bor\b|\band\b)\s*", words.strip()):
        found |= _read_one(re.sub(r"^(?:any|all|the)\s+", "", part))
    return found


def _read_one(part: str) -> set[Allergen]:
    # "peanuts please" is still about peanuts, so also try only the first words.
    words = part.split()
    for count in (2, 1):
        candidate = " ".join(words[:count])
        if candidate in ("nut", "nuts"):
            return {Allergen.PEANUT, Allergen.TREE_NUT}  # Unclear which, so both.
        try:
            return {parse_allergen(candidate)}
        except ValueError:
            continue
    return set()
