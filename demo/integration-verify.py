"""Run the non-destructive integration tests against a disposable demo database.

Creates (or reuses) `datainsight_it_platform` inside the isolated demo MySQL,
migrates it with Alembic, seeds the platform, then runs the integration tests
that do not need Redis or the owner-authorized migration manifest.

Never prints credentials.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PY = ROOT / "backend" / ".venv" / "Scripts" / "python.exe"
DATABASE = "datainsight_it_platform"


def backend_env(state: dict) -> dict[str, str]:
    env = os.environ.copy()
    env.update(
        {
            "PYTHONPATH": str(ROOT / "backend" / "src"),
            "PYTHONDONTWRITEBYTECODE": "1",
            "MYSQL_HOST": "127.0.0.1",
            "MYSQL_PORT": str(state["mysql_port"]),
            "MYSQL_DATABASE": DATABASE,
            "MYSQL_USER": "demo_app",
            "MYSQL_PASSWORD": state["app_password"],
            "JWT_SECRET_KEY": state["jwt_secret"],
            "INITIAL_ADMIN_USERNAME": state["admin_username"],
            "INITIAL_ADMIN_PASSWORD": state["admin_password"],
            "APP_ENV": "test",
        }
    )
    return env


def provision(state: dict) -> None:
    import pymysql

    connection = pymysql.connect(
        host="127.0.0.1",
        port=state["mysql_port"],
        user="root",
        password=state["root_password"],
        charset="utf8mb4",
    )
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                f"CREATE DATABASE IF NOT EXISTS `{DATABASE}` "
                "CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci"
            )
            cursor.execute(f"GRANT ALL ON `{DATABASE}`.* TO 'demo_app'@'%'")
            cursor.execute("FLUSH PRIVILEGES")
        connection.commit()
    finally:
        connection.close()


def run(args: list[str], env: dict[str, str], cwd: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(args, cwd=cwd, env=env, capture_output=True, text=True, encoding="utf-8")


def main() -> int:
    started = dt.datetime.now(dt.UTC)
    state = json.loads((ROOT / "demo/.runtime.json").read_text(encoding="utf-8"))
    env = backend_env(state)
    receipt: dict[str, object] = {"started_utc": started.isoformat(), "database": DATABASE}

    provision(state)
    migration = run([str(PY), "-B", "-m", "alembic", "upgrade", "head"], env, ROOT / "backend")
    receipt["migration_ok"] = migration.returncode == 0
    if migration.returncode:
        receipt["migration_error"] = (migration.stderr or "").strip().splitlines()[-1:]
    seed = run([str(PY), "-B", "-m", "datainsight.cli.init_platform", "seed"], env, ROOT / "backend")
    receipt["seed_ok"] = seed.returncode == 0

    tests = run(
        [
            str(PY),
            "-B",
            "-m",
            "pytest",
            "tests/integration",
            "-q",
            "-m",
            "integration",
            "-k",
            "not redis and not migration",
        ],
        env,
        ROOT / "backend",
    )
    summary = (tests.stdout or "").strip().splitlines()[-1:] or [""]
    receipt.update(
        {
            "pytest_exit": tests.returncode,
            "pytest_summary": summary[0],
            "deselected_reason": "redis 需共用 Redis；migration 需负责人授权的可丢弃 MySQL 清单",
            "status": "PASS"
            if tests.returncode == 0 and receipt["migration_ok"] and receipt["seed_ok"]
            else "FAIL",
        }
    )
    receipt["finished_utc"] = dt.datetime.now(dt.UTC).isoformat()
    stamp = started.strftime("%Y%m%dT%H%M%S%fZ")
    path = ROOT / "demo/logs" / f"integration-{stamp}.json"
    path.write_text(json.dumps(receipt, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(receipt, ensure_ascii=False))
    return 0 if receipt["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
