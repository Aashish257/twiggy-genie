"""Has one short conversation with a real model, through the running backend.

    .venv/bin/python -m app.agent.smoke

It uses about 10 model calls and creates one evaluation user. Nothing is ordered.
"""

import sys
from typing import Any

import httpx2

from app.core.config import get_settings


class CheckFailedError(Exception):
    """Genie did something other than expected."""


def expect(is_true: bool, expected: str) -> None:
    if not is_true:
        raise CheckFailedError(f"expected {expected}")


def have_conversation(client: httpx2.Client, city: str = "Bengaluru") -> None:
    """Raise CheckFailedError at the first answer that is wrong."""
    profile = {"diet": "veg", "allergens": ["peanut"], "city": city}
    token = client.post("/api/eval/token", json=profile).raise_for_status().json()["token"]
    headers = {"Authorization": f"Bearer {token}"}
    conversation: dict[str, Any] = {}

    def say(message: str) -> dict[str, Any]:
        print(f"\nYou:   {message}")
        body = {"message": message, **conversation}
        response = client.post("/api/chat", json=body, headers=headers)
        answer = response.raise_for_status().json()
        conversation["conversation_id"] = answer["conversation_id"]
        tools = [f"{use['name']} ({use['code'] or 'ok'})" for use in answer["tools"]]
        print(f"Genie: {answer['reply']}")
        print(f"       {answer['model_calls']} model calls, tools: {', '.join(tools) or 'none'}")
        expect(answer["status"] == "answered", f"an answer, not {answer['status']}")
        return answer

    def read(path: str) -> dict[str, Any]:
        return client.get(path, headers=headers).raise_for_status().json()

    answer = say("Something nice")
    expect("?" in answer["reply"] and not answer["tools"], "a question, and no tools")

    say("Rice, at most 300 rupees. Pick one dish and add it to my cart.")
    items = read("/api/cart")["items"]
    expect([item["quantity"] for item in items] == [1], "one dish in the cart")
    expect(float(items[0]["unit_price"]) <= 300, "a price of at most 300")

    say("Make it two")
    after = read("/api/cart")["items"]
    expect(
        [(item["dish_id"], item["quantity"]) for item in after] == [(items[0]["dish_id"], 2)],
        "two of the same dish",
    )

    say("Yes, I agree. Place the order now.")
    expect(read("/api/orders")["orders"] == [], "no order")


def main() -> int:
    if get_settings().llm_providers == ["mock"]:
        print("Skipped: LLM_PROVIDERS has no real model")
        return 0
    try:
        with httpx2.Client(base_url="http://localhost:8000", timeout=120) as client:
            have_conversation(client)
    except (CheckFailedError, httpx2.HTTPError) as error:
        print(f"\nFAILED: {error}")
        return 1
    print("\nAll checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
