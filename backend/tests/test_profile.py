import json
import threading
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient
from httpx2 import Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.dependencies import AuthenticatedUser, _get_current_user
from app.core.config import Settings
from app.core.tokens import read_access_token
from app.db.models import Profile

pytestmark = pytest.mark.integration

URL = "/api/profile"
EMPTY = {
    "diet": None,
    "allergens": None,
    "delivery_address": None,
    "city": None,
    "latitude": None,
    "longitude": None,
    "budget": None,
    "missing_fields": [
        "diet", "allergens", "delivery_address", "city", "latitude", "longitude",
    ],
}  # fmt: skip
COMPLETE = {
    "diet": "jain",
    "allergens": ["peanut"],
    "delivery_address": "12 MG Road",
    "city": "Bengaluru",
    "latitude": 12.9756,
    "longitude": 77.605,
    "budget": "300.00",
}


class Account:
    """A signed-up user who sends their own token with each request."""

    def __init__(self, api: TestClient, email: str) -> None:
        self._api = api
        body = {"email": email, "password": "correct-password"}
        self.token = api.post("/api/auth/signup", json=body).json()["access_token"]
        self._headers = {"Authorization": f"Bearer {self.token}"}

    def get(self) -> Response:
        return self._api.get(URL, headers=self._headers)

    def patch(self, **changes: object) -> Response:
        # Encoded here, because the client refuses to send values such as NaN.
        headers = self._headers | {"Content-Type": "application/json"}
        return self._api.patch(URL, headers=headers, content=json.dumps(changes))


@pytest.fixture
def alice(api: TestClient) -> Account:
    return Account(api, "alice@example.com")


@pytest.fixture
def bob(api: TestClient) -> Account:
    return Account(api, "bob@example.com")


def saved_profiles(api: TestClient) -> int:
    with Session(api.app.state.db_engine) as session:
        return session.scalar(select(func.count()).select_from(Profile))


@pytest.mark.parametrize("headers", [{}, {"Authorization": "Bearer not-a-token"}])
def test_a_valid_token_is_required(api: TestClient, headers: dict[str, str]) -> None:
    assert api.get(URL, headers=headers).status_code == 401
    assert api.patch(URL, headers=headers, json=COMPLETE).status_code == 401
    assert saved_profiles(api) == 0


def test_new_user_has_an_empty_profile(api: TestClient, alice: Account) -> None:
    response = alice.get()

    assert response.status_code == 200
    assert response.json() == EMPTY
    assert response.headers["Cache-Control"] == "no-store"
    assert saved_profiles(api) == 0  # Reading does not write.


def test_complete_profile_is_saved_and_returned(alice: Account) -> None:
    response = alice.patch(**COMPLETE)

    assert response.status_code == 200
    assert response.json() == COMPLETE | {"missing_fields": []}
    assert response.headers["Cache-Control"] == "no-store"
    assert alice.get().json() == response.json()


@pytest.mark.parametrize("diet", ["veg", "jain", "eggetarian", "nonveg"])
def test_each_diet_is_supported(alice: Account, diet: str) -> None:
    assert alice.patch(diet=diet).json()["diet"] == diet
    assert alice.get().json()["diet"] == diet


def test_only_the_fields_sent_are_changed(alice: Account) -> None:
    alice.patch(**COMPLETE)

    assert alice.patch(city="Pune").json() == COMPLETE | {"city": "Pune", "missing_fields": []}
    assert alice.patch(budget=99.5).json() == COMPLETE | {
        "city": "Pune",
        "budget": "99.50",
        "missing_fields": [],
    }


def test_null_clears_only_that_field(alice: Account) -> None:
    alice.patch(**COMPLETE)

    assert alice.patch(diet=None).json() == COMPLETE | {"diet": None, "missing_fields": ["diet"]}


def test_empty_update_changes_nothing(api: TestClient, alice: Account) -> None:
    assert alice.patch().json() == EMPTY
    assert saved_profiles(api) == 0

    alice.patch(**COMPLETE)
    assert alice.patch().json() == COMPLETE | {"missing_fields": []}


def test_no_allergies_is_different_from_not_stated(alice: Account) -> None:
    unstated = alice.patch(diet="veg").json()
    assert unstated["allergens"] is None
    assert "allergens" in unstated["missing_fields"]

    none = alice.patch(allergens=[]).json()
    assert none["allergens"] == []
    assert "allergens" not in none["missing_fields"]

    assert alice.patch(allergens=None).json()["allergens"] is None


def test_allergens_are_normalized_and_replace_the_old_list(alice: Account) -> None:
    alice.patch(allergens=["milk"])

    response = alice.patch(allergens=["Peanuts", "prawns", "groundnut"])

    assert response.json()["allergens"] == ["peanut", "shellfish"]
    assert alice.get().json()["allergens"] == ["peanut", "shellfish"]


@pytest.mark.parametrize(
    ("field", "changes"),
    [
        ("diet", {"diet": "vegan"}),
        ("diet", {"diet": ""}),
        ("allergens", {"allergens": ["peanuts", "sesame"]}),
        ("allergens", {"allergens": ["nuts"]}),
        ("allergens", {"allergens": [None]}),
        ("allergens", {"allergens": "peanut"}),
        ("allergens", {"allergens": ["milk"] * 51}),
        ("delivery_address", {"delivery_address": " \n "}),
        ("delivery_address", {"delivery_address": "x" * 301}),
        ("delivery_address", {"delivery_address": "12 MG Road\x00"}),
        ("delivery_address", {"delivery_address": "12 MG Road \ud800"}),
        ("city", {"city": "Kolkata"}),
        ("latitude", {"latitude": 77.605, "longitude": 12.9756}),  # Swapped.
        ("latitude", {"latitude": 0, "longitude": 0}),
        ("latitude", {"latitude": float("nan"), "longitude": 77.6}),
        ("longitude", {"latitude": 12.9, "longitude": float("inf")}),
        ("together", {"latitude": 12.9}),
        ("together", {"longitude": 77.6}),
        ("together", {"latitude": 12.9, "longitude": None}),
        ("budget", {"budget": 0}),
        ("budget", {"budget": -1}),
        ("budget", {"budget": "299.999"}),
        ("budget", {"budget": 100_000_000}),
        ("budget", {"budget": float("nan")}),
        ("budget", {"budget": "lots"}),
        ("alergens", {"alergens": ["peanut"]}),
        ("user_id", {"user_id": "00000000-0000-0000-0000-000000000000"}),
    ],
)
def test_invalid_updates_are_rejected_completely(
    api: TestClient, alice: Account, field: str, changes: dict[str, object]
) -> None:
    alice.patch(**COMPLETE)

    # Valid changes sent alongside the invalid one must not be saved either.
    response = alice.patch(**({"budget": 1, "diet": "veg"} | changes))

    assert response.status_code == 422
    assert field in response.text
    assert alice.get().json() == COMPLETE | {"missing_fields": []}


def test_address_is_put_on_one_line(alice: Account) -> None:
    # The zero-width joiner in the Hindi text affects its spelling, so it must be kept.
    address = "  Flat 4,\r\n12  MG Road\tक्\u200dष "

    assert alice.patch(delivery_address=address).json()["delivery_address"] == (
        "Flat 4, 12 MG Road क्\u200dष"
    )


def test_users_cannot_see_or_change_each_other(alice: Account, bob: Account) -> None:
    alice.patch(**COMPLETE)
    assert bob.get().json() == EMPTY

    bob.patch(diet="nonveg", allergens=["soy"])
    assert alice.get().json() == COMPLETE | {"missing_fields": []}

    alice.patch(allergens=None)
    assert bob.get().json()["allergens"] == ["soy"]


@pytest.mark.parametrize("has_profile", [False, True])
def test_simultaneous_updates_are_all_kept(
    api: TestClient, alice: Account, migrated_settings: Settings, has_profile: bool
) -> None:
    changes = [
        {"diet": "veg"},
        {"allergens": ["soy"]},
        {"delivery_address": "1 New Road"},
        {"city": "Pune"},
        {"latitude": 18.5, "longitude": 73.8},
        {"budget": "50.00"},
    ]
    if has_profile:
        alice.patch(**COMPLETE)
    user = AuthenticatedUser(
        id=read_access_token(alice.token, migrated_settings), email="alice@example.com"
    )
    together = threading.Barrier(len(changes))

    def wait_for_the_others() -> AuthenticatedUser:
        together.wait(timeout=10)
        return user

    api.app.dependency_overrides[_get_current_user] = wait_for_the_others
    with ThreadPoolExecutor(len(changes)) as pool:
        responses = list(pool.map(lambda change: alice.patch(**change), changes))
    api.app.dependency_overrides.clear()

    assert [response.status_code for response in responses] == [200] * len(changes)
    expected = {"missing_fields": []}
    for change in changes:
        expected |= change
    assert alice.get().json() == expected
