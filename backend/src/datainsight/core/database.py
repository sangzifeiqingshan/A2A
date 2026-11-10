from sqlalchemy import URL, Engine, create_engine

from datainsight.core.config import Settings


def build_database_url(settings: Settings) -> URL:
    return URL.create(
        drivername="mysql+pymysql",
        username=settings.mysql_user,
        password=settings.mysql_password,
        host=settings.mysql_host,
        port=settings.mysql_port,
        database=settings.mysql_database,
        query={"charset": "utf8mb4"},
    )


def create_database_engine(settings: Settings) -> Engine:
    return create_engine(build_database_url(settings), pool_pre_ping=True)
