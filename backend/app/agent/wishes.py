"""Finds the delivery time, spice level and quantity in what the user writes, without a model.

It reads only clear phrases. If one of them is clearly meant but can be understood in more than
one way, it returns a question for the user instead of a guess.
"""

import re
from dataclasses import dataclass
from enum import StrEnum

# The same meaning as in the description of the search filters.
MILD, SPICY, HOTTEST = 2, 4, 5
LONGEST_MINUTES = 600


class Topic(StrEnum):
    TIME = "time"
    SPICE = "spice"
    QUANTITY = "quantity"


QUESTIONS = {
    Topic.TIME: "What is the longest delivery time that you accept, in minutes? For example,"
    ' reply "within 30 minutes".',
    Topic.SPICE: "How spicy may it be? 0 is not spicy at all, 2 is mild, 4 is spicy and 5 is the"
    ' hottest. For example, reply "spice level 3 at most".',
    Topic.QUANTITY: 'How many portions do you want? For example, reply "3 plates".',
}


@dataclass(frozen=True)
class Wishes:
    max_eta_minutes: int | None = None
    forgets_time: bool = False
    # Both None if the message says nothing about it. Otherwise they replace the earlier ones.
    min_spice: int | None = None
    max_spice: int | None = None
    forgets_spice: bool = False
    quantity: int | None = None
    is_new_total: bool = False  # "Make it 3" is about a dish that may be in the cart already.
    is_other_quantity: bool = False  # "2 more" or several numbers, which the model must read.
    is_substitution: bool = False
    unclear: Topic | None = None


_LAST = r"(?:max(?:imum)?|or less|or faster|or sooner|at most|tops|ke andar|mein|me\b)"
_FINE = r"(?:is|are|would be|will be) (?:also )?(?:fine|ok|okay|good|enough|alright)"
_ABOUT = r"(?P<about>about|around|approximately|approx\.?|roughly|~|like|maybe)"
_AMOUNT = r"(?:\d{1,3}\s*(?:-|–|to)\s*)?(?P<amount>\d{1,3}|half an|an|one|two)"
_UNIT = r"[\s-]*(?P<unit>min(?:ute)?s?|h(?:ou)?rs?)\b"
_BEFORE = (
    r"(?:within|in|under|below|max(?:imum)?(?: of)?|at most|up ?to|less than|(?:no|not) more"
    r" than|no longer than)"
)
_TIME = re.compile(
    rf"\b(?P<before>{_BEFORE})\s+(?:{_ABOUT}\s*)?(?:the next\s+)?{_AMOUNT}{_UNIT}"
    rf"|(?<![\w-]){_AMOUNT.replace('amount', 'amount2')}{_UNIT.replace('unit', 'unit2')}"
    rf"\s*(?:{_LAST}|{_FINE}|delivery\b)"
)
# "Here within 25" could mean minutes or rupees, and "by 8" is a time of day.
_NUMBER_ONLY = re.compile(
    r"\b(?:arriv\w*|deliver\w*|reach\w*|here|to me)\s+(?:within|in|under|by|before)\s+"
    r"(?:about |around )?\d{1,3}(?![\d.,]*\d)(?!\s*(?:₹|rs\b|rupees|inr|/-|km|kilomet))"
    r"(?!\s*-?\s*(?:min|h(?:ou)?r))"
)
_NO_TIME = re.compile(
    r"\b(?:(?:remove|forget|ignore|drop) (?:the |my |any )?(?:delivery )?time(?: limit)?"
    r"|no (?:delivery )?time limit"
    r"|time (?:does not|doesn't) matter|any (?:delivery )?time is (?:fine|ok|okay)"
    r"|(?:no|not in a|no need to) (?:hurry|rush))\b"
)
# "Will my order arrive in 10 minutes?" is a question, and not a limit.
_ABOUT_AN_ORDER = re.compile(r"\b(?:track|where|when|will|has|did|is)\b.*\bmy (?:order|food)\b")

_LEVEL = re.compile(
    r"(?:\b(?P<before>at least|min(?:imum)?|at most|max(?:imum)?|up ?to|(?:no|not) more than"
    r"|under|below|above|over)\s+)?"
    r"\b(?:spice|spicy|spiciness)(?P<word> level)?\s*(?:of|is|:|=)?\s*"
    r"(?P<middle>at least|min(?:imum)?|at most|max(?:imum)?|up ?to|under|below|above|over)?\s*"
    r"(?P<low>\d{1,2})(?!\d)(?:\s*(?:-|–|to)\s*(?P<high>\d)\b)?"
    r"\s*(?P<after>or more|or above|or higher|or hotter|and above|and up|\+|at least|min(?:imum)?"
    r"|or less|or below|or lower|or milder|at most|max(?:imum)?)?"
)
_AT_LEAST = frozenset(
    "at least|min|minimum|or more|or above|or higher|or hotter|and above|and up|+".split("|")
)
_AT_MOST = frozenset(
    "at most|max|maximum|up to|upto|no more than|not more than|or less|or below|or lower"
    "|or milder".split("|")
)
_NO_SPICE_LIMIT = re.compile(
    r"\b(?:(?:remove|forget|ignore|drop) (?:the |my )?spic(?:e|iness)(?: level| limit)?"
    r"|no spice limit|any spice(?: level)?|spice(?: level)? (?:does not|doesn't) matter"
    r"|(?:don't|do not) mind (?:it |if it is |if it's )?spic(?:e|y))\b"
)
_UNCLEAR_SPICE = re.compile(
    r"\b(?:(?:not|n't)(?: \w+)?(?: too| very| so| that| overly| super)|too|(?:a )?(?:little|bit)"
    r"|slightly|somewhat|moderately|medium|kind of|fairly) (?:spicy|spice|hot)\b"
    r"|\bspicy,? but not (?:too|very|so|that)\b|\bmedium spic\w*|\bnot (?:too )?mild\b"
    r"|\bsomething (?:really |very )?hot\b"
)
_MILD = re.compile(
    r"\bmild(?:er|ly)?\b(?!(?: \w+){0,2} (?:allerg|intoleran))|\bbland\b"
    r"|\b(?:not|no|non|nothing|without|less|low|zero|avoid|kam)[ -]"
    r"(?:any |extra |eat |like |want )?(?:it )?"
    r"(?:spicy|spices?|teekha|tikha|mirch)\b"
    r"|\b(?:don't|do not|can't|cannot|can not) (?:like|want|eat|have|handle)"
    r"(?: it| anything| any| very)? (?:spicy|spices?)\b"
    r"|\b(?:teekha|tikha) (?:nahi|nahin|mat)\b"
)
_SPICY = re.compile(r"\b(?:spicy|spicier|fiery|teekha|tikha)\b")
_ASKS_ABOUT_SPICE = re.compile(
    r"^\W*(?:is|are|was|were|does|do|how|why|which|what makes)\b[^.!]*\bspic\w*[^.!]*\?*$"
)

_NUMBERS = {
    word: number
    for number, word in enumerate(
        "one two three four five six seven eight nine ten eleven twelve".split(), start=1
    )
} | {"fifteen": 15, "twenty": 20, "a dozen": 12, "dozen": 12, "a couple of": 2}
_COUNT = rf"(?P<count>\d{{1,3}}|{'|'.join(sorted(_NUMBERS, key=len, reverse=True))})\b"
_NOT_PORTIONS = (
    r"(?![.,]?\d)(?!\s*[-–]?\s*(?:min|h(?:ou)?rs?\b|days?\b|weeks?\b|[ap]\.?m\b|o'clock|rupee|rs\b"
    r"|inr|₹|/-|km\b|stars?\b|%|hundred|thousand|k\b|to \d|-|option|dish(?:es)?\b|restaurant"
    r"|place|choice|suggestion|recommendation|idea|item|kind|type|different|other|time|level"
    r"|(?:that|which|with|of (?:them|these|those|your))\b))"
)
_PORTIONS = r"(?:plates?|portions?|servings?|pieces?|pcs|boxes|box|bowls?|orders?|parcels?)"
_QUANTITY = re.compile(
    rf"\b(?:order|get|add|want|need|send|give|take|book|buy|have|like|just|only)(?: me| us)?\s+"
    rf"{_COUNT}{_NOT_PORTIONS}(?=\s*(?:\w|$|[.,!]))"
)
_START = re.compile(rf"^\W*{_COUNT}{_NOT_PORTIONS}(?=\s+[^\W\d]|\W*$)")
_COUNTED = re.compile(rf"\b{_COUNT}\s*(?:x\b|{_PORTIONS}\b)")
_NEW_TOTAL = re.compile(
    rf"\b(?:make|change|set)\s+(?:it|that|this|them|(?:the )?quantity)\s+(?:to\s+)?"
    rf"{_COUNT}{_NOT_PORTIONS}"
)
_FOR_PEOPLE = re.compile(rf"\bfor\s+(?:the\s+)?{_COUNT}{_NOT_PORTIONS}")
_ANOTHER_ITEM = re.compile(
    rf"(?:,|\band\b|\bplus\b|&|\+)\s*(?:{_COUNT}{_NOT_PORTIONS}|an?\b|some\b)\s*[^\W\d]"
)
_RELATIVE = re.compile(
    rf"\b(?:{_COUNT.replace('count', 'more')} (?:more|less|fewer|extra)|another|remove|fewer"
    r"|take out)\b"
)
_UNCLEAR_QUANTITY = re.compile(rf"\b(?:a few|some|several|many|enough) {_PORTIONS}\b")
_SUBSTITUTION = re.compile(r"\b(?:instead|replace|swap|substitute|switch)\b")


def read_wishes(text: str, asked: Topic | None = None) -> Wishes:
    """Read a message. After a question, a number alone answers it."""
    text = " ".join(text.lower().replace("’", "'").split())
    number = re.fullmatch(r"\D{0,15}(\d{1,3})\D{0,15}", text) if asked else None
    minutes, unclear_time = _read_time(text)
    spice, unclear_spice = _read_spice(text)
    quantity, is_new_total, is_other = _read_quantity(text)
    if number and asked is Topic.TIME and minutes is None:
        minutes = _valid_minutes(int(number[1]))
        unclear_time = minutes is None
        quantity = None
    if number and asked is Topic.SPICE and spice == (None, None):
        spice = (None, int(number[1])) if int(number[1]) <= HOTTEST else (None, None)
        unclear_spice = spice == (None, None)
        quantity = None
    if number and asked is Topic.QUANTITY and quantity is None:
        quantity = int(number[1]) or None
    unclear = None
    if unclear_time:
        unclear = Topic.TIME
    elif unclear_spice:
        unclear = Topic.SPICE
    elif quantity is None and _UNCLEAR_QUANTITY.search(text):
        unclear = Topic.QUANTITY
    return Wishes(
        max_eta_minutes=minutes,
        forgets_time=bool(_NO_TIME.search(text)),
        min_spice=spice[0],
        max_spice=spice[1],
        forgets_spice=bool(_NO_SPICE_LIMIT.search(text)),
        quantity=quantity,
        is_new_total=is_new_total,
        is_other_quantity=is_other,
        is_substitution=bool(_SUBSTITUTION.search(text)),
        unclear=unclear,
    )


def without_times(text: str) -> str:
    """Leave out "here within 25", so that it is not read as a price either."""
    return _NUMBER_ONLY.sub(" ", text.lower())


def _read_time(text: str) -> tuple[int | None, bool]:
    """Return the longest time in minutes, and whether the user must be asked for it."""
    if _ABOUT_AN_ORDER.search(text):
        return None, False
    minutes, is_unclear = None, bool(_NUMBER_ONLY.search(text))
    for match in _TIME.finditer(text):  # The last one wins, as with prices.
        amount, unit = match["amount"] or match["amount2"], match["unit"] or match["unit2"]
        number = {"half an": 0.5, "an": 1, "one": 1, "two": 2}.get(amount)
        number = int(amount) if number is None else number
        minutes = _valid_minutes(int(number * 60) if unit.startswith("h") else int(number))
        is_unclear = minutes is None or match["about"] is not None
    return (None if is_unclear else minutes), is_unclear


def _valid_minutes(minutes: int) -> int | None:
    return minutes if 1 <= minutes <= LONGEST_MINUTES else None


def _read_spice(text: str) -> tuple[tuple[int | None, int | None], bool]:
    """Return the lowest and highest level, and whether the user must be asked."""
    nothing = (None, None)
    if _NO_SPICE_LIMIT.search(text):
        return nothing, False
    # "Spicy 2 dosas" has no level, but "max spice 2" does.
    levels = [
        match
        for match in _LEVEL.finditer(text)
        if match["word"] or match["before"] or match["middle"] or match["after"]
    ]
    if levels:
        limits = _read_level(levels[-1])
        return limits or nothing, limits is None
    if _ASKS_ABOUT_SPICE.search(text):
        return nothing, False
    if _UNCLEAR_SPICE.search(text):
        return nothing, True
    rest, count = _MILD.subn(" ", text)
    is_spicy = bool(_SPICY.search(rest))
    if count and is_spicy:
        return nothing, True
    if count:
        return (None, MILD), False
    return ((SPICY, None) if is_spicy else nothing), False


def _read_level(match: re.Match[str]) -> tuple[int | None, int | None] | None:
    low = int(match["low"])
    if low > HOTTEST:
        return None
    if match["high"]:
        high = int(match["high"])
        return (low, high) if low <= high <= HOTTEST else None
    words = {match["before"], match["middle"], match["after"]}
    if words & {"under", "below"}:
        return (None, low - 1) if low else None
    if words & {"above", "over"}:
        return (low + 1, None) if low < HOTTEST else None
    if words & _AT_MOST:
        return None, low
    if words & _AT_LEAST:
        return low, None
    return low, low


def _read_quantity(text: str) -> tuple[int | None, bool, bool]:
    """Return the quantity, whether it is a new total, and whether only the model can read it."""
    if _RELATIVE.search(text):
        return None, False, True
    if match := _NEW_TOTAL.search(text):
        return _number(match), True, False
    found = {}
    for pattern in (_QUANTITY, _START, _COUNTED):
        for match in pattern.finditer(text):
            found[match.start("count")] = match
    if not found:
        found = {match.start("count"): match for match in _FOR_PEOPLE.finditer(text)}
        found = {start: match for start, match in found.items() if _number(match) <= 20}
    if not found:
        return None, False, False
    first = found[min(found)]
    other = _ANOTHER_ITEM.search(text, first.end("count"))
    if len({_number(match) for match in found.values()}) > 1 or other:
        return None, False, True
    return _number(first) or None, False, False


def _number(match: re.Match[str]) -> int:
    count = match["count"]
    return _NUMBERS[count] if count in _NUMBERS else int(count)
