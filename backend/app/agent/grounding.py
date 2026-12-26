"""Finds claims in the model's answer that no tool result supports."""

import re
from collections.abc import Iterable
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


def _value(number: str) -> Decimal:
    return Decimal(number.replace(",", ""))
