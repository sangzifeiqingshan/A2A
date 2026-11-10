from datetime import UTC, datetime, timedelta

import jwt
import pytest
from pydantic_settings import BaseSettings

from datainsight.core.config import Settings
from datainsight.core.security import (
    create_access_token,
    decode_access_token,
    hash_password,
    validate_jwt_settings,
    verify_password,
)

SECRET = "unit-test-secret-that-is-long-enough-for-hs256"

# Use the inherited runtime constructor, including dotenv and alias keywords.
settings_class: type[BaseSettings] = Settings


def settings() -> Settings:
    config = settings_class(
        _env_file=None,
        JWT_SECRET_KEY=SECRET,
        JWT_ALGORITHM="HS256",
        JWT_ISSUER="test-issuer",
        JWT_AUDIENCE="test-audience",
    )
    assert isinstance(config, Settings)
    return config


def test_password_hash_and_verification() -> None:
    first = hash_password("correct horse battery staple")
    second = hash_password("correct horse battery staple")

    assert first != second
    assert first != "correct horse battery staple"
    assert verify_password("correct horse battery staple", first)
    assert not verify_password("wrong password", first)
    assert not verify_password("x", "not-an-argon2-hash")
    assert not verify_password("", first)
    with pytest.raises(ValueError):
        hash_password("")


def test_jwt_round_trip_and_required_claims() -> None:
    token = create_access_token(42, settings())
    claims = decode_access_token(token, settings())

    assert claims["sub"] == "42"
    assert claims["typ"] == "access"
    assert "iat" in claims and "exp" in claims


@pytest.mark.parametrize(
    "token",
    [
        "not-a-token",
        jwt.encode(
            {
                "sub": "42",
                "iat": datetime.now(UTC),
                "exp": datetime.now(UTC) - timedelta(seconds=1),
                "iss": "test-issuer",
                "aud": "test-audience",
                "typ": "access",
            },
            SECRET,
            algorithm="HS256",
        ),
        jwt.encode(
            {"sub": "42", "exp": datetime.now(UTC) + timedelta(minutes=1)},
            SECRET,
            algorithm="HS256",
        ),
        jwt.encode(
            {
                "sub": "42",
                "iat": datetime.now(UTC),
                "exp": datetime.now(UTC) + timedelta(minutes=1),
                "iss": "test-issuer",
                "aud": "test-audience",
                "typ": "access",
            },
            "wrong-signing-secret-that-is-long-enough",
            algorithm="HS256",
        ),
        jwt.encode({"sub": "42"}, key="", algorithm="none"),
    ],
)
def test_invalid_jwt_is_rejected(token: str) -> None:
    with pytest.raises(ValueError):
        decode_access_token(token, settings())


def test_weak_jwt_secret_is_rejected() -> None:
    with pytest.raises(RuntimeError, match="JWT_SECRET_KEY"):
        config = settings_class(_env_file=None, JWT_SECRET_KEY="weak")
        assert isinstance(config, Settings)
        create_access_token(1, config)


def test_production_rejects_example_secret() -> None:
    config = settings_class(
        _env_file=None,
        APP_ENV="production",
        JWT_SECRET_KEY="replace-with-at-least-32-character-secret",
    )
    assert isinstance(config, Settings)
    with pytest.raises(RuntimeError, match="placeholder"):
        validate_jwt_settings(config)
