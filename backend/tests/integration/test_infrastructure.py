import uuid

import pytest
from sqlalchemy import text

from datainsight.core.config import Settings
from datainsight.core.database import create_database_engine
from datainsight.core.redis_client import create_redis_client


@pytest.mark.integration
def test_mysql_select_one_and_database_name() -> None:
    settings = Settings()
    engine = create_database_engine(settings)
    try:
        with engine.connect() as connection:
            assert connection.execute(text("SELECT 1")).scalar_one() == 1
            database_name: str = connection.execute(text("SELECT DATABASE()")).scalar_one()
            assert isinstance(database_name, str)
            assert database_name == settings.mysql_database
    finally:
        engine.dispose()


@pytest.mark.integration
def test_redis_ping_set_get_delete() -> None:
    settings = Settings()
    client = create_redis_client(settings)
    key = f"datainsight:integration:{uuid.uuid4()}"
    try:
        assert client.ping() is True
        assert client.set(key, "integration-ok", ex=30) is True
        assert client.get(key) == "integration-ok"
        assert client.delete(key) == 1
        assert client.get(key) is None
    finally:
        client.close()
