from datetime import UTC, datetime, timedelta
from typing import Any

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

from datainsight.core.config import Settings

_password_hasher = PasswordHasher()


def hash_password(password: str) -> str:
    if not password:
        raise ValueError("password must not be empty")
    return _password_hasher.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    if not password or not password_hash:
        return False
    try:
        return _password_hasher.verify(password_hash, password)
    except (InvalidHashError, VerificationError, VerifyMismatchError):
        return False


def _settings_key(settings: Settings) -> str:
    if not settings.jwt_secret_key or len(settings.jwt_secret_key) < 32:
        raise RuntimeError("JWT_SECRET_KEY must be at least 32 characters")
    if settings.app_env.lower() in {"prod", "production"}:
        normalized_key = settings.jwt_secret_key.strip().lower()
        if any(marker in normalized_key for marker in ("replace", "placeholder", "change-me")):
            raise RuntimeError("JWT_SECRET_KEY must not be a placeholder in production")
    if settings.jwt_algorithm != "HS256":
        raise RuntimeError("unsupported JWT algorithm")
    return settings.jwt_secret_key


def validate_jwt_settings(settings: Settings) -> None:
    _settings_key(settings)


def create_access_token(subject: int, settings: Settings) -> str:
    now = datetime.now(UTC)
    payload = {
        "sub": str(subject),
        "iat": now,
        "exp": now + timedelta(minutes=settings.jwt_access_token_minutes),
        "iss": settings.jwt_issuer,
        "aud": settings.jwt_audience,
        "typ": "access",
    }
    return jwt.encode(payload, _settings_key(settings), algorithm="HS256")


def decode_access_token(token: str, settings: Settings) -> dict[str, Any]:
    if not token:
        raise ValueError("invalid token")
    try:
        claims = jwt.decode(
            token,
            _settings_key(settings),
            algorithms=["HS256"],
            issuer=settings.jwt_issuer,
            audience=settings.jwt_audience,
            options={"require": ["sub", "iat", "exp", "iss", "aud", "typ"]},
        )
    except jwt.PyJWTError as exc:
        raise ValueError("invalid token") from exc
    if claims.get("typ") != "access":
        raise ValueError("invalid token")
    return claims
