import pytest
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError
from pydantic import SecretStr

from app.core.passwords import hash_password, needs_rehash, verify_password

PASSWORD = SecretStr("correct horse battery staple")


def test_hash_uses_argon2id_and_hides_the_password() -> None:
    password_hash = hash_password(PASSWORD)

    assert password_hash.startswith("$argon2id$")
    assert PASSWORD.get_secret_value() not in password_hash


def test_same_password_gets_a_different_hash_each_time() -> None:
    assert hash_password(PASSWORD) != hash_password(PASSWORD)


@pytest.mark.parametrize(
    ("attempt", "expected"),
    [
        ("correct horse battery staple", True),
        ("Correct horse battery staple", False),
        ("correct horse battery staple ", False),
        ("", False),
    ],
)
def test_only_the_exact_password_verifies(attempt: str, expected: bool) -> None:
    assert verify_password(SecretStr(attempt), hash_password(PASSWORD)) is expected


def test_malformed_hash_is_an_error_not_a_wrong_password() -> None:
    with pytest.raises(InvalidHashError):
        verify_password(PASSWORD, "not-a-hash")


def test_weaker_settings_need_a_rehash() -> None:
    weak_hash = PasswordHasher(time_cost=1, memory_cost=8192).hash(PASSWORD.get_secret_value())

    assert verify_password(PASSWORD, weak_hash)
    assert needs_rehash(weak_hash)
    assert not needs_rehash(hash_password(PASSWORD))
