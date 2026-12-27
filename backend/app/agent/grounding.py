"""Finds claims in the model's answer that no tool result supports."""

import re
import unicodedata
from collections.abc import Collection, Iterable
from decimal import Decimal

from app.llm.types import Message

_NUMBER = r"\d[\d,]*(?:\.\d+)?"
_MONEY = re.compile(
    rf"(?:₹|\brs\.?|\binr)\s*({_NUMBER})|({_NUMBER})\s*(?:₹|rs\b|inr\b|rupees?\b|/-)", re.I
)
_MINUTES = re.compile(rf"({_NUMBER})()\s*-?\s*min(?:ute)?s?\b", re.I)
_CLAIM = re.compile(
    r"\bi(?:'ve| have)?(?: just| now| already)? (?:placed|ordered|cancell?ed)\b"
    r"|(?<!no )\border (?:has been|was|is|is now)(?: now| successfully)?"
    r" (?:placed|confirmed|cancell?ed)\b",
    re.I,
)


def unsupported_claims(
    reply: str, history: Iterable[Message], *, order_was_read: bool
) -> list[str]:
    """Return the prices, times and order statuses in the reply that nobody has stated.

    This compares numbers, not meaning. It cannot notice a real price on the wrong dish.
    """
    known = {
        _value(number)
        for message in history
        for number in re.findall(_NUMBER, message.content)
    }
    reply = reply.replace("’", "'")
    claims = [
        match.group().strip()
        for pattern in (_MONEY, _MINUTES)
        for match in pattern.finditer(reply)
        if _value(match[1] or match[2]) not in known
    ]
    if not order_was_read:
        claims += [match.group() for match in _CLAIM.finditer(reply)]
    return claims


# "Not available because of your diet". Only these words blame something of the user.
_BLAME = re.compile(
    r"\b(?:because of|due to|owing to|based on|given|(?:for|with|match\w*|fits?|suits?|meets?)"
    r"(?=[^.]{0,15}\byour\b))(?P<blamed>[^.!?\n]*)",
    re.I,
)
_DENIES = re.compile(r"\b(?:no|not|none|nothing|unavailable|unfortunately|\w+n't|cannot)\b", re.I)
_BLAMED = {
    "diet": re.compile(r"\b(?:diet|vegetarian|vegan|veg|non-?veg|jain|eggetarian)\b", re.I),
    "allergens": re.compile(r"\ballerg\w*", re.I),
    "price": re.compile(r"\b(?:budget|price limit)\b", re.I),
    "spice": re.compile(r"\bspic\w*", re.I),
    "delivery_time": re.compile(r"\bdelivery time\b", re.I),
}


def invented_reasons(reply: str, verified: Collection[str]) -> list[str]:
    """Return what the reply blames for finding nothing, although the search ruled it out.

    Without a verified reason, nothing can be said. "Dietary restrictions" can also mean
    allergies, so it is not taken as a diet.
    """
    if not verified:
        return []
    found = []
    for sentence in re.split(r"(?<=[.!?])\s|\n", reply.replace("’", "'")):
        if not _DENIES.search(sentence):
            continue
        for match in _BLAME.finditer(sentence):
            found += [
                name
                for name, words in _BLAMED.items()
                if name not in verified and name not in found and words.search(match["blamed"])
            ]
    return found


def is_meaningless(reply: str) -> bool:
    """Whether there is nothing to read, as in "." or "null"."""
    # Letters, numbers and marks. Hindi writes most vowels as marks.
    words = "".join(c for c in reply if unicodedata.category(c)[0] in "LNM").casefold()
    return len(words) < 2 or words in ("null", "none", "nan", "undefined", "empty")


def _value(number: str) -> Decimal:
    return Decimal(number.replace(",", ""))
