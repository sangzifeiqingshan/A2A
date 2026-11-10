import pytest
from pydantic_settings import BaseSettings

from datainsight.core.config import Settings
from datainsight.core.database import build_database_url, create_database_engine
from datainsight.core.logging import configure_logging, log_startup
from datainsight.core.redis_client import create_redis_client

# Use the inherited runtime constructor, including dotenv and alias keywords.
settings_class: type[BaseSettings] = Settings


def test_settings_have_safe_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    settings = settings_class(_env_file=None)
    assert isinstance(settings, Settings)

    assert settings.app_env == "development"
    assert settings.openai_api_key == ""


def test_environment_values_override_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("APP_PORT", "8123")
    monkeypatch.setenv("LOG_LEVEL", "DEBUG")

    settings = settings_class(_env_file=None)
    assert isinstance(settings, Settings)

    assert settings.app_port == 8123
    assert settings.log_level == "DEBUG"


def test_connection_settings_have_development_defaults(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for variable in (
        "MYSQL_HOST",
        "MYSQL_PORT",
        "MYSQL_DATABASE",
        "MYSQL_USER",
        "MYSQL_PASSWORD",
        "REDIS_HOST",
        "REDIS_PORT",
        "REDIS_PASSWORD",
        "REDIS_DB",
        "REDIS_TIMEOUT",
    ):
        monkeypatch.delenv(variable, raising=False)

    settings = settings_class(_env_file=None)
    assert isinstance(settings, Settings)

    assert settings.mysql_host == "127.0.0.1"
    assert settings.mysql_port == 13306
    assert settings.mysql_password == ""
    assert settings.redis_port == 16379
    assert settings.redis_timeout == 2.0


def test_database_url_preserves_special_password_characters() -> None:
    settings = settings_class(_env_file=None, MYSQL_PASSWORD="p@ss:/?#% word")
    assert isinstance(settings, Settings)

    url = build_database_url(settings)

    assert url.drivername == "mysql+pymysql"
    assert url.password == "p@ss:/?#% word"
    assert "p@ss:/?#% word" not in url.render_as_string(hide_password=True)

    engine = create_database_engine(settings)
    assert engine.url.password == "p@ss:/?#% word"
    engine.dispose()


def test_redis_client_uses_settings_without_connecting() -> None:
    settings = settings_class(
        _env_file=None,
        REDIS_HOST="localhost",
        REDIS_PORT=16379,
        REDIS_PASSWORD="redis-secret",
        REDIS_DB=4,
        REDIS_TIMEOUT=1.5,
    )
    assert isinstance(settings, Settings)

    client = create_redis_client(settings)

    assert client.connection_pool.connection_kwargs["host"] == "localhost"
    assert client.connection_pool.connection_kwargs["port"] == 16379
    assert client.connection_pool.connection_kwargs["password"] == "redis-secret"
    assert client.connection_pool.connection_kwargs["db"] == 4
    assert client.connection_pool.connection_kwargs["socket_timeout"] == 1.5
    client.close()


def test_startup_logging_does_not_emit_secret(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    secrets = {
        "OPENAI_API_KEY": "test-openai-secret",
        "MYSQL_PASSWORD": "test-mysql-secret",
        "REDIS_PASSWORD": "test-redis-secret",
    }
    for variable, secret in secrets.items():
        monkeypatch.setenv(variable, secret)
    settings = settings_class(_env_file=None)
    assert isinstance(settings, Settings)

    configure_logging("INFO")
    with caplog.at_level("INFO", logger="datainsight"):
        log_startup(settings.app_name, settings.app_env)

    for secret in secrets.values():
        assert secret not in caplog.text
