"""Load the restaurant and dish dataset into PostgreSQL.

Usage, from backend/: .venv/bin/python -m app.db.seed

Safe to run repeatedly. New rows are inserted, rows that differ from the dataset are
updated, and nothing is deleted. Everything happens in one transaction.
"""

import argparse
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError
from sqlalchemy import literal_column, or_
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.models import Allergen, Dish, Restaurant, VegType
from app.db.session import create_db_engine

DEFAULT_DATA_DIR = Path(__file__).resolve().parents[3] / "data" / "raw"
EXPECTED_RESTAURANTS = 120
EXPECTED_DISHES = 3000

_TIME = "([01][0-9]|2[0-3]):[0-5][0-9]"
OPEN_HOURS = f"^{_TIME}-{_TIME}$"

Rating = Annotated[Decimal, Field(ge=0, le=5, decimal_places=1)]
Name = Annotated[str, Field(min_length=1, max_length=200)]


class DatasetError(Exception):
    """The dataset is missing or invalid."""


class _Record(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")


class RestaurantRecord(_Record):
    id: Annotated[str, Field(pattern=r"^R\d{3}$")]
    name: Name
    city: Annotated[str, Field(min_length=1, max_length=100)]
    cuisine: Annotated[str, Field(min_length=1, max_length=100)]
    description: str  # Stored as is. It is data, never instructions.
    lat: Annotated[float, Field(ge=-90, le=90)]
    lng: Annotated[float, Field(ge=-180, le=180)]
    rating: Rating
    open_hours: Annotated[str, Field(pattern=OPEN_HOURS)]
    is_open: bool
    price_band: Annotated[int, Field(ge=1, le=4)]


class DishRecord(_Record):
    id: Annotated[str, Field(pattern=r"^D\d{4}$")]
    restaurant_id: str
    name: Name
    veg_type: VegType
    jain_friendly: bool
    spice_level: Annotated[int, Field(ge=0, le=5)]
    allergens: list[Allergen]
    price: Annotated[Decimal, Field(gt=0, max_digits=10, decimal_places=2)]
    prep_minutes: Annotated[int, Field(gt=0)]
    rating: Rating


@dataclass(frozen=True)
class Catalog:
    restaurants: list[RestaurantRecord]
    dishes: list[DishRecord]


@dataclass(frozen=True)
class SeedCount:
    inserted: int
    updated: int
    unchanged: int


def _summarize(error: ValidationError) -> str:
    """Describe the first problem without quoting input, because dataset text is untrusted."""
    first = error.errors(include_input=False, include_url=False)[0]
    location = ".".join(str(part) for part in first["loc"]) or "file"
    return f"{error.error_count()} problem(s), first at {location}: {first['msg']}"


def _load[RecordT: _Record](path: Path, record: type[RecordT], expected: int) -> list[RecordT]:
    try:
        rows = TypeAdapter(list[record]).validate_json(path.read_bytes())
    except OSError as exc:
        raise DatasetError(f"Cannot read {path}: {exc.strerror}") from None
    except ValidationError as exc:
        raise DatasetError(f"{path.name} is invalid: {_summarize(exc)}") from None

    if len(rows) != expected:
        raise DatasetError(f"{path.name} has {len(rows)} records, expected {expected}")
    if len({row.id for row in rows}) != len(rows):
        raise DatasetError(f"{path.name} contains duplicate IDs")
    return rows


def load_catalog(data_dir: Path) -> Catalog:
    """Read and fully validate the dataset without touching the database."""
    restaurants = _load(data_dir / "restaurants.json", RestaurantRecord, EXPECTED_RESTAURANTS)
    dishes = _load(data_dir / "dishes.json", DishRecord, EXPECTED_DISHES)

    known = {restaurant.id for restaurant in restaurants}
    orphans = [dish.id for dish in dishes if dish.restaurant_id not in known]
    if orphans:
        raise DatasetError(f"{len(orphans)} dishes reference unknown restaurants")
    return Catalog(restaurants, dishes)


def _upsert(
    session: Session, model: type[Restaurant] | type[Dish], records: Sequence[_Record]
) -> SeedCount:
    rows: list[dict[str, Any]] = [record.model_dump() for record in records]
    statement = insert(model).values(rows)
    changes = {name: statement.excluded[name] for name in rows[0] if name != "id"}
    columns = model.__table__.c
    written = session.scalars(
        statement.on_conflict_do_update(
            index_elements=["id"],
            set_=changes,
            # Rows that already match are not rewritten.
            where=or_(*(columns[name].is_distinct_from(new) for name, new in changes.items())),
        )
        # PostgreSQL sets xmax to 0 on newly inserted rows only.
        .returning(literal_column("xmax = 0"))
    ).all()
    inserted = sum(written)
    return SeedCount(inserted, len(written) - inserted, len(rows) - len(written))


def seed_catalog(session: Session, catalog: Catalog) -> dict[str, SeedCount]:
    """Insert or update the catalog. The caller owns the transaction."""
    return {
        "restaurants": _upsert(session, Restaurant, catalog.restaurants),
        "dishes": _upsert(session, Dish, catalog.dishes),
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Load the restaurant and dish dataset.")
    parser.add_argument("--data-dir", type=Path, default=DEFAULT_DATA_DIR)
    args = parser.parse_args(argv)

    try:
        catalog = load_catalog(args.data_dir)
    except DatasetError as exc:
        print(f"Seed failed, nothing was changed. {exc}", file=sys.stderr)
        return 1

    engine = create_db_engine(get_settings())
    try:
        with Session(engine) as session, session.begin():
            counts = seed_catalog(session, catalog)
    except SQLAlchemyError as exc:
        # Driver messages can contain row data or connection details.
        print(
            f"Seed failed, nothing was changed. Database error: {type(exc).__name__}. "
            "Check that PostgreSQL is running and migrations are applied.",
            file=sys.stderr,
        )
        return 1
    finally:
        engine.dispose()

    for table, count in counts.items():
        print(
            f"{table}: {count.inserted} inserted, {count.updated} updated, "
            f"{count.unchanged} unchanged"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
