"""Whether the user agreed to an order or a cancellation. Code decides this, not the model."""

import re
import time
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

APPROVAL_SECONDS = 5 * 60


class Action(StrEnum):
    ORDER = "order"
    CANCELLATION = "cancellation"


@dataclass
class Pending:
    """The one question that Genie has asked and that the user's next message can answer."""

    action: Action
    # Exactly what the user was shown, as returned by the MCP server.
    details: dict[str, Any]
    asked_at: float = field(default_factory=time.monotonic)
    # True after an attempt whose answer was lost.
    may_have_happened: bool = False

    @property
    def is_expired(self) -> bool:
        return time.monotonic() - self.asked_at > APPROVAL_SECONDS


class Answer(StrEnum):
    YES = "yes"
    NO = "no"
    UNCLEAR = "unclear"  # About the question, but not a clear answer. Ask again.
    OTHER = "other"  # About something else.


_YES = {"yes", "yeah", "yep", "yup", "confirm", "confirmed", "approve", "approved", "agree",
        "haan", "हाँ", "हां"}  # fmt: skip
_NO = {"no", "nope", "nah", "not", "don't", "dont", "stop", "nahi", "nahin", "नहीं"}
_VAGUE = {"ok", "okay", "k", "sure", "fine", "alright", "hmm", "maybe", "perhaps", "probably",
          "guess", "think", "wait", "later", "cool", "great", "good", "👍"}  # fmt: skip
# These say nothing by themselves, but may stand next to a clear answer.
_NEUTRAL = {"i", "it", "this", "that", "the", "my", "order", "place", "now", "please", "go",
            "ahead", "do", "to", "genie", "thanks", "ji"}  # fmt: skip
_DOUBT = {"hmm", "maybe", "perhaps", "probably", "guess", "think", "wait", "later"}


def read_answer(text: str, action: Action) -> Answer:
    """Every word must be known. "Yes, but make it three" is therefore not a yes."""
    words = set(re.split(r"[\s.,!;:]+", text.lower().replace("’", "'"))) - {""}
    yes, no, neutral = _YES, _NO, _NEUTRAL
    if action is Action.ORDER:
        no = no | {"cancel"}
    else:
        neutral = neutral | {"cancel"}  # "Cancel it" only repeats the request.
    if not words or not words <= yes | no | _VAGUE | neutral:
        return Answer.OTHER
    has_yes, has_no = bool(words & yes), bool(words & no)
    if has_no and not has_yes:
        return Answer.NO
    if has_yes and not has_no and not words & _DOUBT:
        return Answer.YES
    return Answer.UNCLEAR
