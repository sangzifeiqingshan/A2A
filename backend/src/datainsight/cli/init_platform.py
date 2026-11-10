from __future__ import annotations

import argparse
import asyncio
import json
import sys

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from datainsight.core.async_database import create_async_database_engine, create_session_factory
from datainsight.core.config import get_settings
from datainsight.services.platform_seed import (
    SEED_LOCK_NAME,
    platform_status,
    seed_platform,
    validate_admin_credentials,
)


async def _run(mode: str) -> int:
    settings = get_settings()
    username = settings.initial_admin_username
    engine = create_async_database_engine(settings)
    try:
        if mode == "status":
            factory = create_session_factory(engine)
            async with factory() as session:
                print(json.dumps(await platform_status(session, username), sort_keys=True))
                return 0
        print(f"Platform initialization target: {settings.mysql_database}; mode: seed")
        validate_admin_credentials(username, settings.initial_admin_password)
        async with engine.connect() as connection:
            lock_acquired = await connection.scalar(
                text("SELECT GET_LOCK(:lock_name, 10)"), {"lock_name": SEED_LOCK_NAME}
            )
            await connection.commit()
            if lock_acquired != 1:
                raise RuntimeError("could not acquire platform seed lock")
            try:
                async with connection.begin():
                    async with AsyncSession(
                        bind=connection,
                        expire_on_commit=False,
                        join_transaction_mode="create_savepoint",
                    ) as session:
                        report = await seed_platform(
                            session, username, settings.initial_admin_password
                        )
                        await session.commit()
                print(json.dumps(report.__dict__, sort_keys=True))
                return 0
            finally:
                await connection.execute(
                    text("SELECT RELEASE_LOCK(:lock_name)"), {"lock_name": SEED_LOCK_NAME}
                )
                await connection.commit()
    except (RuntimeError, ValueError, SQLAlchemyError) as exc:
        message = str(exc) if isinstance(exc, (RuntimeError, ValueError)) else type(exc).__name__
        print(f"initialization failed: {message}", file=sys.stderr)
        return 1
    finally:
        await engine.dispose()


def main() -> None:
    parser = argparse.ArgumentParser(description="Initialize platform roles, permissions and admin")
    parser.add_argument("command", choices=("seed", "status"), nargs="?", default="seed")
    args = parser.parse_args()
    raise SystemExit(asyncio.run(_run(args.command)))


if __name__ == "__main__":
    main()
