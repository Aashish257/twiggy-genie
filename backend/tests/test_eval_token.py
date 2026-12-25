from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.routes import evaluation
from app.core.config import Settings
from app.core.tokens import read_access_token
from app.core.vocabulary import City
from app.db.models import Profile, User

pytestmark = pytest.mark.integration

URL = "/api/eval/token"
BODY = {"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 400}


def saved(api: TestClient, model: type[User] | type[Profile]) -> list:
    with Session(api.app.state.db_engine) as session:
        return list(session.scalars(select(model)))


def profile_of(api: TestClient, token: str) -> dict[str, object]:
    response = api.get("/api/profile", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 200
    return response.json()


def test_exact_contract(api: TestClient) -> None:
    response = api.post(URL, json=BODY)

    assert response.status_code == 200
    assert list(response.json()) == ["token"]
    assert isinstance(response.json()["token"], str)
    assert response.headers["Cache-Control"] == "no-store"


def test_token_gives_access_to_the_requested_profile(api: TestClient) -> None:
    token = api.post(URL, json=BODY).json()["token"]

    assert profile_of(api, token) == {
        "diet": "veg",
        "allergens": ["peanut"],
        "city": "Bengaluru",
        "budget": "400.00",
        "delivery_address": "Evaluation address, Bengaluru",
        "latitude": 12.9716,
        "longitude": 77.5946,
        "missing_fields": [],
    }


@pytest.mark.parametrize("diet", ["veg", "jain", "eggetarian", "nonveg"])
def test_each_diet_is_supported(api: TestClient, diet: str) -> None:
    token = api.post(URL, json=BODY | {"diet": diet}).json()["token"]
    assert profile_of(api, token)["diet"] == diet


@pytest.mark.parametrize("city", list(City))
def test_every_city_has_a_repeatable_location(api: TestClient, city: City) -> None:
    profiles = [
        profile_of(api, api.post(URL, json=BODY | {"city": city}).json()["token"])
        for _ in range(2)
    ]

    assert profiles[0] == profiles[1]
    assert profiles[0]["missing_fields"] == []


def test_allergens_are_normalized(api: TestClient) -> None:
    body = BODY | {"allergens": ["Peanuts", "groundnut", "milk"]}
    token = api.post(URL, json=body).json()["token"]
    assert profile_of(api, token)["allergens"] == ["dairy", "peanut"]


@pytest.mark.parametrize("budget", [{}, {"budget": None}])
def test_budget_is_optional(api: TestClient, budget: dict[str, None]) -> None:
    # Most of the sample intents have no budget.
    body = {"diet": "jain", "allergens": [], "city": "Mumbai"} | budget
    profile = profile_of(api, api.post(URL, json=body).json()["token"])

    assert profile["budget"] is None
    assert profile["allergens"] == []
    assert profile["missing_fields"] == []


@pytest.mark.parametrize(
    "body",
    [
        {},
        {key: value for key, value in BODY.items() if key != "diet"},
        {key: value for key, value in BODY.items() if key != "allergens"},
        {key: value for key, value in BODY.items() if key != "city"},
        BODY | {"diet": "vegan"},
        BODY | {"allergens": None},
        BODY | {"allergens": ["sesame"]},
        BODY | {"allergens": ["nuts"]},
        BODY | {"city": "Kolkata"},
        BODY | {"budget": 0},
        BODY | {"budget": "10.001"},
        BODY | {"user_id": "00000000-0000-0000-0000-000000000000"},
    ],
)
def test_invalid_requests_create_nothing(api: TestClient, body: dict[str, object]) -> None:
    assert api.post(URL, json=body).status_code == 422
    assert saved(api, User) == []


def test_failure_while_saving_the_profile_removes_the_user(
    api: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The user is inserted first, and then PostgreSQL refuses this latitude.
    monkeypatch.setitem(evaluation.DELIVERY_COORDINATES, City.BENGALURU, (91.0, 77.5946))

    with pytest.raises(IntegrityError, match="latitude_range"):
        api.post(URL, json=BODY)

    assert saved(api, User) == []
    assert saved(api, Profile) == []


def test_parallel_requests_create_separate_users(
    api: TestClient, migrated_settings: Settings
) -> None:
    count = 40
    with ThreadPoolExecutor(20) as pool:
        responses = list(pool.map(lambda _: api.post(URL, json=BODY), range(count)))

    assert [response.status_code for response in responses] == [200] * count
    user_ids = {
        read_access_token(response.json()["token"], migrated_settings) for response in responses
    }
    assert len(user_ids) == count
    assert {user.id for user in saved(api, User)} == user_ids
    assert {profile.user_id for profile in saved(api, Profile)} == user_ids


def test_evaluation_users_are_isolated(api: TestClient) -> None:
    first, second = (api.post(URL, json=BODY).json()["token"] for _ in range(2))
    before = profile_of(api, second)

    api.patch(
        "/api/profile",
        json={"diet": "nonveg", "allergens": []},
        headers={"Authorization": f"Bearer {first}"},
    )

    assert profile_of(api, first)["diet"] == "nonveg"
    assert profile_of(api, second) == before


def test_password_login_is_impossible(api: TestClient) -> None:
    api.post(URL, json=BODY)
    [user] = saved(api, User)
    account = {"email": user.email, "password": "any-password-at-all"}

    assert user.password_hash is None
    assert api.post("/api/auth/login", json=account).status_code == 422
    # Signing up with the address, to give it a password, is impossible too.
    assert api.post("/api/auth/signup", json=account).status_code == 422
    assert api.post(
        "/api/auth/signup", json=account | {"email": f"someone@{evaluation.EMAIL_DOMAIN}"}
    ).status_code == 422


def test_requests_are_rate_limited(api: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(evaluation, "TOKENS_PER_IP", 3)
    assert [api.post(URL, json=BODY).status_code for _ in range(3)] == [200] * 3
    assert api.post(URL, json=BODY | {"diet": "vegan"}).status_code == 422

    response = api.post(URL, json=BODY)

    assert response.status_code == 429
    assert int(response.headers["Retry-After"]) > 0
    assert len(saved(api, User)) == 3
    other_address = TestClient(api.app, client=("203.0.113.7", 50000))
    assert other_address.post(URL, json=BODY).status_code == 200


def test_the_limit_leaves_room_for_automated_evaluations() -> None:
    assert evaluation.TOKENS_PER_IP >= 40 * 10  # All sample intents, ten times.
