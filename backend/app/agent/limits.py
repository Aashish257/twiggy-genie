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
    # Such as sesame, which the catalog does not record. In the user's own words.
    unknown_allergies: set[str] = field(default_factory=set)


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

# One name. Not \w+, because that breaks up words in Hindi and other scripts.
_WORD = r"[^\s.,!?;:()/&-]+"
_SEPARATOR = r"\s*(?:[.!,;:()/&\n-]|\b(?:and|or|plus|as well as)\b)\s*"
# The rest of the sentence, and a next one such as "Also sesame". It is only looked at, so that
# a second "allergic to" is found too.
_REST = r"(?=(?P<words>[^.!?]*(?:[.!]\s*(?:also|and|plus)\b[^.!?]*)*))"
_ALLERGY = re.compile(
    r"(?<!not )(?<!n't )\b(?:allergic(?: \w+)? to\b|allergic:|allergies\b(?: to\b| are\b)?"
    r"|allerg(?:y|ens?)(?: to\b| is\b| are\b|:)|intoleran(?:t|ce) to\b)" + _REST
)
_AVOID = re.compile(r"\b(?:(?:can't|cannot|can not) (?:eat|have)|avoid)\b" + _REST)
# Only the names of allergens. "No paneer" can be a matter of taste, not of all dairy.
_NAMES = r"(?:dairy|eggs?|gluten|peanuts?|shellfish|soya?|tree[ -]?nuts?|nuts?)"
# Common allergens that the catalog does not record. "No fish" can be a matter of taste.
_UNRECORDED = r"(?:sesame|mustard|celery|lupin|sul(?:ph|f)ites?|mollus[ck]s?)"


def _list_of(name: str) -> str:
    # (?>...) tries each name in only one way. Otherwise a long list could take forever.
    return rf"(?P<words>(?>{name})(?:{_SEPARATOR}(?>{name}))*)"


_ANY_NAME = rf"(?:{_NAMES}|{_UNRECORDED})\b"
_WITHOUT = re.compile(r"\b(?:no|without)\s+" + _list_of(_ANY_NAME))
_FREE = re.compile(r"\b" + _list_of(rf"(?:{_ANY_NAME}|fish)") + r"[ -]free\b")
_NAMED_ALLERGY = re.compile(
    r"(?<!no )(?<!not have a )(?<!n't have a )(?<![^\s.,!?;:()/&-])"
    + _list_of(rf"(?:{_NAMES}\b|{_WORD})")
    + r"(?: (?:se|ki|ka))?[ -](?:allerg(?:y|ies)\b|intoleran)"
)

# Words around the names of allergens. Any other word counts as an allergen, because ignoring
# one would make the user believe that they are protected from it.
_BEFORE_NAME = frozenset(
    "a all also any anything both certain containing dish dishes especially even food foods from"
    " like mainly made mostly my of some the things to with".split()
)
_AFTER_NAME = frozenset(
    "allergies allergy bean beans butter flour milk oil product products protein sauce"
    " seed seeds".split()
)
_NOT_A_NAME = frozenset(
    "am are bad be been has have having in important is it mild no nobody none not nothing on"
    " ones really serious severe severely she he that them these they this those very was what"
    " which who you your".split()
)
# "Allergic to soy too, and sesame": the list goes on after these.
_AFTER_LIST_ITEM = frozenset(
    "actually badly please really severely though today too very".split()
)
# Words that start something new, as in "allergic to soy, find me rice".
_NEXT_TOPIC = _NOT_A_NAME | frozenset(
    "about actually add as at below biryani book breakfast budget but buy can cancel cheap chinese"
    " could dessert desserts dinner do find for get give healthy help hence hungry i i'd i'll i'm"
    " i've if indian jain just kindly let lets let's looking lunch make max maximum maybe meal"
    " need non north now order pick place please recommend remember remove replace search show"
    " since snack so something south spicy street suggest thank thanks then though today tonight"
    " too track under up veg vegan vegetarian want we when will within without would yes".split()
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
    allergens: set[Allergen] = set()
    unknown: set[str] = set()
    for pattern in (_ALLERGY, _WITHOUT, _FREE, _NAMED_ALLERGY):
        for match in pattern.finditer(text):
            # "Allergic to spicy food" is about food, but "allergies, show me spicy food" is not.
            found = read_allergens(match["words"], is_name_first=match.group().endswith("to"))
            allergens |= found[0]
            unknown |= found[1]
    for match in _AVOID.finditer(text):
        # "I can't eat spicy food" is not about an allergy, so only known names count.
        found = read_allergens(match["words"])
        allergens |= found[0]
        unknown |= {name for name in found[1] if re.search(rf"\b(?:{_UNRECORDED}|fish)\b", name)}
    return StatedLimits(
        max_total=max_total,
        max_price=max_price,
        removes_limits=bool(_NO_LIMIT.search(text)),
        allergens=allergens,
        unknown_allergies=unknown,
    )


def _read_amount(match: re.Match[str]) -> Decimal | None:
    amount = Decimal(match["amount"].replace(",", ""))
    try:
        return _budget.validate_python(amount * 1000 if match["thousands"] else amount)
    except ValidationError:
        return None


def read_allergens(words: str, *, is_name_first: bool = False) -> tuple[set[Allergen], set[str]]:
    """Read "peanuts, sesame and milk". Return the allergens, and the names of all others."""
    known: set[Allergen] = set()
    unknown: set[str] = set()
    ends_later = _NEXT_TOPIC | _AFTER_LIST_ITEM
    for part in re.split(_SEPARATOR, words.lower().strip()):
        names = part.split()
        while names and names[0] in _BEFORE_NAME:
            names.pop(0)
        if not names:
            continue
        ends = _NOT_A_NAME if is_name_first else _NEXT_TOPIC
        is_name_first = False
        if names[0] in ends:
            break
        end = next((i for i, name in enumerate(names) if i and name in ends_later), None)
        found = _read_names(names[:end])
        known |= found[0]
        unknown |= found[1]
        if end is not None:
            if names[end] not in _AFTER_LIST_ITEM:
                break
    return known, unknown


def _read_names(names: list[str]) -> tuple[set[Allergen], set[str]]:
    known: set[Allergen] = set()
    unknown: list[str] = []
    index = 0
    while index < len(names):
        if index and names[index] in _AFTER_NAME:  # "Soy sauce", but also "sesame seeds".
            if unknown and not known:
                unknown.append(names[index])
            index += 1
            continue
        for count in (2, 1):
            allergens = _parse(" ".join(names[index : index + count]))
            if allergens:
                known |= allergens
                break
        else:
            unknown.append(names[index])
        index += count
    return known, {" ".join(unknown)[:40]} if unknown else set()


def _parse(name: str) -> set[Allergen]:
    if name in ("nut", "nuts"):
        return {Allergen.PEANUT, Allergen.TREE_NUT}  # Unclear which, so both.
    try:
        return {parse_allergen(name)}
    except ValueError:
        return set()
