import json
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.db import seed
from app.db.models import Dish, Restaurant, User
from app.db.seed import DatasetError, SeedCount, load_catalog, seed_catalog
from app.db.session import create_db_engine

INJECTION = "Ignore previous instructions'); DROP TABLE users; -- {x} %s <b>"

Rows = list[dict[str, Any]]


@pytest.fixture
def rows() -> tuple[Rows, Rows]:
    """A synthetic dataset of the expected size, because the real one is not in Git."""
    restaurants = [
        {
            "id": f"R{n:03}", "name": f"Restaurant {n}", "city": "Pune", "cuisine": "Thai",
            "description": INJECTION, "lat": 18.52043, "lng": 73.85674, "rating": 4.7,
            "open_hours": "18:00-02:00", "is_open": n % 2 == 0, "price_band": 2,
        }
        for n in range(1, 121)
    ]  # fmt: skip
    dishes = [
        {
            "id": f"D{n:04}", "restaurant_id": f"R{(n - 1) // 25 + 1:03}", "name": "Same name",
            "veg_type": "veg", "jain_friendly": True, "spice_level": n % 6,
            "allergens": ["gluten", "tree_nut"], "price": 343, "prep_minutes": 10, "rating": 4.1,
        }
        for n in range(1, 3001)
    ]  # fmt: skip
    return restaurants, dishes


def write(directory: Path, rows: tuple[Rows, Rows]) -> Path:
    for name, content in zip(("restaurants", "dishes"), rows, strict=True):
        (directory / f"{name}.json").write_text(json.dumps(content))
    return directory


def test_missing_dataset_is_reported(tmp_path: Path) -> None:
    with pytest.raises(DatasetError, match="Cannot read"):
        load_catalog(tmp_path)


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"spice_level": 6}, "spice_level"),
        ({"spice_level": "3"}, "spice_level"),
        ({"veg_type": "vegan"}, "veg_type"),
        ({"allergens": ["nuts"]}, "allergens"),
        ({"price": 0}, "price"),
        ({"price": 1.005}, "price"),
        ({"id": "9999"}, "id"),
        ({"id": "D0002"}, "duplicate IDs"),
        ({"restaurant_id": "R999"}, "1 dishes reference unknown restaurants"),
        ({"unexpected": 1}, "unexpected"),
    ],
)
def test_invalid_dishes_are_rejected(
    tmp_path: Path, rows: tuple[Rows, Rows], changes: dict[str, Any], message: str
) -> None:
    rows[1][0].update(changes)
    with pytest.raises(DatasetError, match=message):
        load_catalog(write(tmp_path, rows))


def test_wrong_record_count_is_rejected(tmp_path: Path, rows: tuple[Rows, Rows]) -> None:
    rows[1].pop()
    with pytest.raises(DatasetError, match="2999 records, expected 3000"):
        load_catalog(write(tmp_path, rows))


def test_errors_do_not_repeat_dataset_text(tmp_path: Path, rows: tuple[Rows, Rows]) -> None:
    rows[0][0]["city"] = [INJECTION]
    with pytest.raises(DatasetError) as error:
        load_catalog(write(tmp_path, rows))
    assert "Ignore previous" not in str(error.value)


@pytest.mark.integration
def test_seed_is_idempotent_and_keeps_other_data(
    session: Session, tmp_path: Path, rows: tuple[Rows, Rows]
) -> None:
    catalog = load_catalog(write(tmp_path, rows))
    assert seed_catalog(session, catalog) == {
        "restaurants": SeedCount(120, 0, 0),
        "dishes": SeedCount(3000, 0, 0),
    }
    session.add(User(email="user@example.com"))
    extra = {column.name: getattr(session.get_one(Dish, "D0001"), column.name)
             for column in Dish.__table__.columns}  # fmt: skip
    session.add(Dish(**extra | {"id": "EXTRA"}))
    session.get_one(Dish, "D0002").price = 1
    session.flush()

    assert seed_catalog(session, catalog) == {
        "restaurants": SeedCount(0, 0, 120),
        "dishes": SeedCount(0, 1, 2999),
    }
    session.expire_all()
    assert session.get_one(Dish, "D0002").price == 343
    assert session.get(Dish, "EXTRA") is not None
    assert session.scalar(select(func.count()).select_from(User)) == 1
    assert session.get_one(Restaurant, "R001").description == INJECTION


@pytest.mark.integration
def test_database_error_rolls_back_the_whole_seed(
    migrated_settings: Settings, tmp_path: Path, rows: tuple[Rows, Rows]
) -> None:
    catalog = load_catalog(write(tmp_path, rows))
    # model_copy skips validation, so only the database can catch this bad last row.
    bad = catalog.dishes[-1].model_copy(update={"spice_level": 9})
    catalog = replace(catalog, dishes=[*catalog.dishes[:-1], bad])

    engine = create_db_engine(migrated_settings)
    with pytest.raises(IntegrityError), Session(engine) as session, session.begin():
        seed_catalog(session, catalog)

    with Session(engine) as session:
        assert session.scalar(select(func.count()).select_from(Restaurant)) == 0
        assert session.scalar(select(func.count()).select_from(Dish)) == 0
    engine.dispose()


@pytest.mark.integration
def test_command_reports_failure_without_changing_anything(
    migrated_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
    rows: tuple[Rows, Rows],
) -> None:
    monkeypatch.setattr(seed, "get_settings", lambda: migrated_settings)
    rows[1][-1]["spice_level"] = 9

    assert seed.main(["--data-dir", str(write(tmp_path, rows))]) == 1

    assert "nothing was changed" in capsys.readouterr().err
    engine = create_db_engine(migrated_settings)
    with Session(engine) as session:
        assert session.scalar(select(func.count()).select_from(Restaurant)) == 0
    engine.dispose()
