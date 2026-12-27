"""Checks a running deployment from outside, the way a browser and an AI assistant use it.

From the repository root:

    backend/.venv/bin/python scripts/check_deployment.py https://twiggy-genie.onrender.com

It creates one account and one evaluation user, who order food and cancel it again. They stay
in the database. It takes about a minute, and sends one message to the language model.
"""

import argparse
import asyncio
import re
import secrets
import sys
import time
import uuid
from collections.abc import Callable
from typing import Any

import httpx2
from mcp import Client
from mcp.client.streamable_http import streamable_http_client

TOOLS = {
    "search_restaurants",
    "get_menu",
    "add_to_cart",
    "view_cart",
    "preview_order",
    "place_order",
    "track_order",
    "cancel_order",
}
PROFILE = {
    "diet": "veg",
    "allergens": ["peanut"],
    "delivery_address": "Deployment check, Bengaluru",
    "city": "Bengaluru",
    "latitude": 12.9716,
    "longitude": 77.5946,
    "budget": 1500,
}
# The free plan of Render can need about a minute to wake up.
WAKE_UP_SECONDS = 150


class CheckFailedError(Exception):
    """The deployment did something other than expected."""


def expect(is_true: bool, expected: str) -> None:
    if not is_true:
        raise CheckFailedError(f"expected {expected}")


def done(what: str, started: float) -> None:
    print(f"  ok  {what} ({time.monotonic() - started:.1f} s)", flush=True)


def check(what: str, action: Callable[[], Any]) -> Any:
    started = time.monotonic()
    try:
        result = action()
    except Exception as error:
        raise CheckFailedError(f"{what}: {error}") from error
    done(what, started)
    return result


def wake_up(client: httpx2.Client) -> None:
    deadline = time.monotonic() + WAKE_UP_SECONDS
    while True:
        try:
            response = client.get("/api/health")
            # While a free service wakes up, Render answers with a web page.
            if response.status_code == 200 and "json" in response.headers["content-type"]:
                return
        except httpx2.TransportError:
            pass
        expect(time.monotonic() < deadline, f"an answer within {WAKE_UP_SECONDS} seconds")
        time.sleep(2)


def check_website(client: httpx2.Client) -> None:
    for path in ("/", "/orders", "/login"):  # Two of them exist only in the browser.
        page = client.get(path)
        expect(page.status_code == 200 and '<div id="root">' in page.text, f"the website at {path}")
        expect("content-security-policy" in page.headers, "security headers")
    script = re.search(r'src="(/assets/[^"]+\.js)"', page.text)
    expect(script is not None, "a script in the page")
    asset = client.get(script[1])
    expect(asset.status_code == 200 and "immutable" in asset.headers["cache-control"], "a script")
    missing = client.get("/api/does-not-exist")
    expect(missing.status_code == 404 and "json" in missing.headers["content-type"], "a JSON 404")


def check_https(client: httpx2.Client) -> None:
    response = client.get(f"http://{client.base_url.host}/api/health")
    location = response.headers.get("location", "")
    expect(response.is_redirect and location.startswith("https://"), "a redirect to HTTPS")


def check_account(client: httpx2.Client) -> dict[str, str]:
    """Sign up, log in and fill in the profile. Returns the header with the token."""
    # example.com is reserved, so the address can belong to nobody.
    account = {
        "email": f"check-{uuid.uuid4().hex[:12]}@example.com",
        "password": secrets.token_urlsafe(24),
    }
    expect(client.post("/api/auth/signup", json=account).status_code == 201, "a new account")
    expect(client.post("/api/auth/signup", json=account).status_code == 409, "no second account")
    wrong = client.post("/api/auth/login", json=account | {"password": "not the password"})
    expect(wrong.status_code == 401, "a refusal of the wrong password")
    login = client.post("/api/auth/login", json=account).raise_for_status().json()
    headers = {"Authorization": f"Bearer {login['access_token']}"}

    expect(client.get("/api/profile").status_code == 401, "a refusal without a token")
    empty = client.get("/api/profile", headers=headers).raise_for_status().json()
    expect(len(empty["missing_fields"]) > 0, "an empty profile")
    saved = client.patch("/api/profile", json=PROFILE, headers=headers).raise_for_status().json()
    expect(saved["missing_fields"] == [], "a complete profile")
    return headers


def find_dish(client: httpx2.Client, headers: dict[str, str]) -> dict[str, Any]:
    found = client.get("/api/restaurants", headers=headers).raise_for_status().json()
    expect(found["total"] > 0, "restaurants. Has the dataset been loaded?")
    restaurant_id = found["restaurants"][0]["id"]
    menu = client.get(f"/api/restaurants/{restaurant_id}/menu", headers=headers)
    dish = menu.raise_for_status().json()["dishes"][0]
    expect("peanut" not in dish["allergens"], "a dish without the user's allergen")
    return dish


def check_model(client: httpx2.Client, headers: dict[str, str]) -> None:
    body = {"message": "Find me one rice dish for at most 400 rupees"}
    answer = client.post("/api/chat", json=body, headers=headers).raise_for_status().json()
    expect(answer["status"] == "answered", f"an answer, not {answer['status']}")
    expect(answer["model_calls"] > 0 and bool(answer["tools"]), "the model to use a tool")


def check_order_in_chat(client: httpx2.Client, headers: dict[str, str]) -> None:
    """Fill the cart, review it in the chat, approve, follow the order and cancel it."""
    dish = find_dish(client, headers)
    body = {"dish_id": dish["id"], "quantity": 1}
    cart = client.post("/api/cart/items", json=body, headers=headers).raise_for_status().json()
    expect(len(cart["items"]) == 1, "one dish in the cart")

    def orders() -> list[dict[str, Any]]:
        return client.get("/api/orders", headers=headers).raise_for_status().json()["orders"]

    review = {"action": "review_order", "message_id": str(uuid.uuid4())}
    with client.stream("POST", "/api/chat/stream", json=review, headers=headers) as response:
        response.raise_for_status()
        events = response.read().decode()
    expect("event: reply" in events and '"awaiting":"order"' in events, "a question to approve")
    expect(orders() == [], "no order before the approval")
    conversation = re.search(r'"conversation_id":"([^"]+)"', events)
    yes = {"message": "yes", "conversation_id": conversation[1]}
    answer = client.post("/api/chat", json=yes, headers=headers).raise_for_status().json()
    placed = orders()
    expect(len(placed) == 1, f"one order after the approval. Genie said: {answer['reply']}")
    expect(placed[0]["status"] == "placed", "the status placed")

    url = f"/api/orders/{placed[0]['id']}"
    deadline = time.monotonic() + 45
    while client.get(url, headers=headers).json()["status"] == "placed":
        expect(time.monotonic() < deadline, "the simulator to accept the order")
        time.sleep(2)
    cancelled = client.post(f"{url}/cancel", headers=headers).raise_for_status().json()
    expect(cancelled["status"] == "cancelled", "a cancelled order")


async def check_mcp(client: httpx2.Client) -> None:
    """Use each of the eight tools once, through the official MCP client."""
    url = str(client.base_url).rstrip("/") + "/mcp"
    expect(client.post("/mcp", json={}).status_code == 401, "a refusal without a token")
    user = {"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 1500}
    token = client.post("/api/eval/token", json=user).raise_for_status().json()["token"]
    headers = {"Authorization": f"Bearer {token}"}
    async with (
        httpx2.AsyncClient(headers=headers, timeout=60) as http,
        Client(streamable_http_client(url, http_client=http)) as mcp,
    ):
        offered = {tool.name for tool in (await mcp.list_tools()).tools}
        expect(offered == TOOLS, f"exactly the eight tools, not {sorted(offered)}")

        async def use(tool: str, **arguments: Any) -> dict[str, Any]:
            started = time.monotonic()
            result = await mcp.call_tool(tool, arguments)
            expect(not result.is_error, f"{tool} to work, not {result.content}")
            done(f"MCP tool {tool}", started)
            return result.structured_content

        found = await use("search_restaurants")
        menu = await use("get_menu", restaurant_id=found["restaurants"][0]["id"])
        dish_id = menu["dishes"][0]["id"]
        await use("add_to_cart", dish_id=dish_id, quantity=2)
        cart = await use("view_cart")
        expect([item["quantity"] for item in cart["items"]] == [2], "two portions in the cart")
        preview = await use("preview_order")
        placed = await use("place_order", confirmation_id=preview["confirmation_id"])
        expect(placed["result"] == "placed", "a placed order")
        order = await use("track_order")
        expect(order["id"] == placed["order"]["id"], "the order that was placed")
        cancelled = await use("cancel_order", order_id=order["id"])
        expect(cancelled["status"] == "cancelled", "a cancelled order")


def check_proxy(client: httpx2.Client) -> None:
    """Wrong logins with a different invented address each time must still be limited."""
    statuses = []
    for number in range(21):
        login = {"email": f"check-{uuid.uuid4().hex[:12]}@example.com", "password": "wrong"}
        headers = {"X-Forwarded-For": f"203.0.113.{number + 1}"}
        statuses.append(client.post("/api/auth/login", json=login, headers=headers).status_code)
    expect(statuses[-1] == 429, f"the last login to be limited, not {statuses[-1]}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("url", help="such as https://twiggy-genie.onrender.com")
    parser.add_argument("--no-model", action="store_true", help="do not use the language model")
    parser.add_argument(
        "--proxy",
        action="store_true",
        help="also check that clients cannot fake their address. You cannot log in from this"
        " address for 15 minutes afterwards",
    )
    args = parser.parse_args()

    started = time.monotonic()
    try:
        with httpx2.Client(base_url=args.url, timeout=120) as client:
            check("The server answers", lambda: wake_up(client))
            check("The database answers", lambda: client.get("/api/health/db").raise_for_status())
            check("Website, assets and security headers", lambda: check_website(client))
            if client.base_url.scheme == "https":
                check("HTTP is redirected to HTTPS", lambda: check_https(client))
            headers = check("Signup, login and profile", lambda: check_account(client))
            if args.no_model:
                print("  --  Not checked: a message to the language model")
            else:
                check("Genie answers with a language model", lambda: check_model(client, headers))
            check(
                "Cart, approval in the chat, placing, tracking and cancelling",
                lambda: check_order_in_chat(client, headers),
            )
            check("All eight MCP tools", lambda: asyncio.run(check_mcp(client)))
            if args.proxy:
                check("Clients cannot fake their address", lambda: check_proxy(client))
    except CheckFailedError as error:
        print(f"FAILED  {error}", file=sys.stderr)
        return 1
    print(f"Everything works ({time.monotonic() - started:.0f} s).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
