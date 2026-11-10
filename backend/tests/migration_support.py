"""Test-only, fail-closed launcher for disposable MySQL migration verification."""

from __future__ import annotations

import argparse
import json
import os
import re
import runpy
import secrets
import subprocess
import sys
import tempfile
import time
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
from typing import Any, cast

from sqlalchemy import URL, create_engine, inspect, text

BACKEND = Path(__file__).resolve().parents[1]
INITIAL = "5e0b915b80a9"
HEAD = "7a4c2f1d9e10"
CURRENT: ContextVar[Any] = ContextVar("step10_resource", default=None)


def validate_manifest(data: Mapping[str, Any]) -> dict[str, Any]:
    required = {
        "run_id",
        "container_id",
        "container_name",
        "host",
        "port",
        "database",
        "user",
        "server_uuid",
    }
    if not required <= data.keys():
        raise ValueError("Incomplete migration manifest")
    run = data["run_id"]
    if not isinstance(run, str) or re.fullmatch(r"[a-f0-9]{8,24}", run) is None:
        raise ValueError("Invalid run ID")
    if data["container_name"] != f"datainsight-step10-{run}":
        raise ValueError("Unexpected container name")
    if (
        not isinstance(data["container_id"], str)
        or re.fullmatch(r"[a-f0-9]{64}", data["container_id"]) is None
    ):
        raise ValueError("Full container ID required")
    if (
        data["host"] != "127.0.0.1"
        or type(data["port"]) is not int
        or not 1024 <= data["port"] <= 65535
        or data["port"] == 13306
    ):
        raise ValueError("Unsafe endpoint")
    if (
        data["database"] != f"datainsight_migration_test_{run}"
        or data["user"] != f"step10_{run[:16]}"
    ):
        raise ValueError("Unsafe database or account")
    if (
        not isinstance(data["server_uuid"], str)
        or re.fullmatch(r"[a-fA-F0-9-]{36}", data["server_uuid"]) is None
    ):
        raise ValueError("Instance UUID required")
    return dict(data)


def validate_container(manifest: Mapping[str, Any], container: Mapping[str, Any]) -> None:
    if (
        container.get("Id") != manifest["container_id"]
        or container.get("Name") != "/" + manifest["container_name"]
    ):
        raise ValueError("Container identity mismatch")
    labels = container.get("Config", {}).get("Labels", {}) or {}
    if (
        labels.get("datainsight.step") != "step10"
        or labels.get("datainsight.run_id") != manifest["run_id"]
    ):
        raise ValueError("Container ownership mismatch")
    if not container.get("State", {}).get("Running"):
        raise ValueError("Container is not running")
    network = container.get("NetworkSettings", {})
    if set(network.get("Networks", {})) != {"bridge"}:
        raise ValueError("Unexpected network")
    ports = network.get("Ports", {}).get("3306/tcp")
    if ports != [{"HostIp": "127.0.0.1", "HostPort": str(manifest["port"])}]:
        raise ValueError("Port binding mismatch")
    if container.get("HostConfig", {}).get("Tmpfs", {}).get("/var/lib/mysql") is None:
        raise ValueError("Disposable tmpfs required")
    if any(m.get("Type") in {"volume", "bind"} for m in container.get("Mounts", [])):
        raise ValueError("Persistent or host mounts forbidden")


def current_resource() -> DisposableMySQL:
    resource = CURRENT.get()
    if not isinstance(resource, DisposableMySQL):
        raise ValueError("No per-case migration resource; use the explicit launcher")
    return resource


def load_manifest() -> dict[str, Any]:
    return validate_manifest(current_resource().manifest)


def container_guard(manifest: Mapping[str, Any]) -> None:
    result = docker(["inspect", manifest["container_id"]], timeout=30)
    validate_container(manifest, inspect_container(result))


def controlled_environment(manifest: Mapping[str, Any]) -> dict[str, str]:
    validate_manifest(manifest)
    resource = current_resource()
    if manifest != resource.manifest:
        raise ValueError("Cross-case manifest forbidden")
    password = resource.password
    allowed = {
        "SYSTEMROOT",
        "WINDIR",
        "COMSPEC",
        "PATH",
        "PATHEXT",
        "TEMP",
        "TMP",
        "USERPROFILE",
        "LOCALAPPDATA",
        "APPDATA",
        "DOCKER_HOST",
        "DOCKER_CONTEXT",
        "DOCKER_CONFIG",
    }
    env = {k: v for k, v in os.environ.items() if k.upper() in allowed}
    env.update(
        {
            "MYSQL_HOST": manifest["host"],
            "MYSQL_PORT": str(manifest["port"]),
            "MYSQL_DATABASE": manifest["database"],
            "MYSQL_USER": manifest["user"],
            "MYSQL_PASSWORD": password,
            "STEP10_MANIFEST": str(resource.directory / "manifest.json"),
            "STEP10_REPORT": str(resource.directory / "report.json"),
            "APP_ENV": "test",
            "PYTHONDONTWRITEBYTECODE": "1",
            "PYTHONPATH": os.pathsep.join([str(BACKEND / "src"), str(BACKEND / "tests")]),
        }
    )
    return env


def record(kind: str, payload: Any) -> None:
    resource = current_resource()
    resource.record(kind, payload)


@contextmanager
def guarded_connection() -> Iterator[Any]:
    manifest = load_manifest()
    container_guard(manifest)
    engine = create_engine(
        URL.create(
            "mysql+pymysql",
            username=manifest["user"],
            password=current_resource().password,
            host=manifest["host"],
            port=manifest["port"],
            database=manifest["database"],
            query={"charset": "utf8mb4"},
        ),
        connect_args={"connect_timeout": 10},
    )
    try:
        with engine.connect() as connection:
            identity = connection.execute(
                text("SELECT DATABASE(), VERSION(), @@server_uuid, CURRENT_USER() ")
            ).one()
            if (
                identity[0] != manifest["database"]
                or not identity[1].startswith("8.4.")
                or identity[2] != manifest["server_uuid"]
                or identity[3].split("@")[0] != manifest["user"]
            ):
                raise ValueError("Database identity mismatch")
            grants = [
                str(row[0]).replace("\\_", "_")
                for row in connection.execute(text("SHOW GRANTS")).fetchall()
            ]
            expected = f"`{manifest['database']}`.*"
            if not any(expected in g and "ALL PRIVILEGES" in g for g in grants):
                raise ValueError("Dedicated database privileges missing")
            if any(
                "GRANT OPTION" in g
                or (" ON " in g and expected not in g and "GRANT USAGE ON *.*" not in g)
                for g in grants
            ):
                raise ValueError("Excessive database privileges")
            record(
                "identity",
                {
                    "database": identity[0],
                    "version": identity[1],
                    "server_uuid": identity[2],
                    "account": identity[3],
                    "grants": grants,
                },
            )
            connection.rollback()
            yield connection
    finally:
        engine.dispose()


def revision(connection: Any) -> str | None:
    if "alembic_version" not in inspect(connection).get_table_names():
        return None
    versions = list(connection.execute(text("SELECT version_num FROM alembic_version")).scalars())
    if len(versions) > 1:
        raise AssertionError("Unexpected multiple revisions")
    return versions[0] if versions else None


def migrate(direction: str, target: str, expected_before: str | None) -> None:
    with guarded_connection() as connection:
        assert revision(connection) == expected_before
    manifest = load_manifest()
    args = [
        sys.executable,
        "-B",
        "-m",
        "alembic",
        "-c",
        str(BACKEND / "alembic.ini"),
        direction,
        target,
    ]
    with tempfile.TemporaryDirectory(prefix="datainsight-step10-") as cwd:
        result = subprocess.run(
            args,
            cwd=cwd,
            env=controlled_environment(manifest),
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=120,
            check=False,
        )
    password = current_resource().password
    record(
        "command",
        {
            "argv": args,
            "starting_revision": expected_before,
            "exit_code": result.returncode,
            "stdout": result.stdout.replace(password, "<redacted>"),
            "stderr": result.stderr.replace(password, "<redacted>"),
        },
    )
    if result.returncode:
        with guarded_connection() as connection:
            record(
                "failure_state", {"revision": revision(connection), "tables": snapshot(connection)}
            )
        raise AssertionError(f"Alembic {direction} {target} failed; see sanitized report")
    with guarded_connection() as connection:
        record("snapshot", {"revision": revision(connection), "tables": snapshot(connection)})


def normalize_default(value: Any) -> str | None:
    if value is None:
        return None
    normalized = str(value).lower().replace(" ", "")
    return (
        normalized[1:-1] if normalized.startswith("(") and normalized.endswith(")") else normalized
    )


def snapshot(connection: Any) -> dict[str, Any]:
    from sqlalchemy.dialects import mysql

    inspector = inspect(connection)
    result: dict[str, Any] = {}
    for name in sorted(set(inspector.get_table_names()) - {"alembic_version"}):
        result[name] = {
            "columns": [
                {
                    "name": c["name"],
                    "type": str(c["type"].compile(dialect=mysql.dialect())).lower(),
                    "nullable": c["nullable"],
                    "default": normalize_default(c["default"]),
                    "autoincrement": c.get("autoincrement", False),
                }
                for c in inspector.get_columns(name)
            ],
            "pk": inspector.get_pk_constraint(name),
            "foreign_keys": inspector.get_foreign_keys(name),
            "unique": inspector.get_unique_constraints(name),
            "indexes": inspector.get_indexes(name),
            "checks": inspector.get_check_constraints(name),
            "options": inspector.get_table_options(name),
        }
    return result


def initial_metadata() -> Any:
    """Build expected schema from the historical upgrade without a DB or DDL."""
    from types import SimpleNamespace

    from sqlalchemy import Index, MetaData, Table

    metadata = MetaData()

    def create_table(name: str, *elements: Any, **options: Any) -> Any:
        return Table(name, metadata, *elements, **options)

    def create_index(name: str, table: str, columns: list[str], **options: Any) -> None:
        Index(name, *(metadata.tables[table].c[column] for column in columns), **options)

    namespace = runpy.run_path(
        str(BACKEND / "alembic/versions/5e0b915b80a9_initial_platform_schema.py")
    )
    upgrade = namespace["upgrade"]
    upgrade.__globals__["op"] = SimpleNamespace(
        create_table=create_table, create_index=create_index, f=lambda name: name
    )
    upgrade()
    return metadata


READINESS_SQL = "SELECT @@server_uuid, VERSION(), DATABASE(), CURRENT_USER()"
READINESS_COMMAND = (
    'MYSQL_PWD="$MYSQL_PASSWORD" mysql --protocol=TCP -h127.0.0.1 '
    '-u"$MYSQL_USER" "$MYSQL_DATABASE" --batch --skip-column-names '
    f'-e "{READINESS_SQL}"'
)


def parse_readiness(output: str, manifest: Mapping[str, Any]) -> str:
    rows = output.strip().splitlines()
    if len(rows) != 1:
        raise ValueError("Unexpected dedicated account identity row count")
    values = rows[0].split("\t")
    if len(values) != 4:
        raise ValueError("Unexpected dedicated account identity response")
    uuid, version, database, account = values
    if (
        re.fullmatch(r"[a-fA-F0-9-]{36}", uuid) is None
        or not version.startswith("8.4.")
        or database != manifest["database"]
        or account.split("@")[0] != manifest["user"]
    ):
        raise ValueError("Dedicated TCP account identity mismatch")
    return uuid


def assert_schema(expected_revision: str | None) -> dict[str, Any]:
    from sqlalchemy import CheckConstraint, UniqueConstraint
    from sqlalchemy.dialects import mysql

    from datainsight.models import Base

    with guarded_connection() as connection:
        assert revision(connection) == expected_revision
        actual = snapshot(connection)
        record("snapshot", {"revision": expected_revision, "tables": actual})
        if expected_revision is None:
            version_exists = "alembic_version" in inspect(connection).get_table_names()
            rows = (
                list(connection.execute(text("SELECT version_num FROM alembic_version")).scalars())
                if version_exists
                else []
            )
            record("base_version_state", {"exists": version_exists, "rows": rows})
            assert rows == []
            assert actual == {}
            return actual
        expected_tables = {
            "users",
            "roles",
            "permissions",
            "user_roles",
            "role_permissions",
            "sessions",
            "messages",
            "agent_tasks",
            "task_steps",
            "step_dependencies",
            "task_events",
            "reports",
            "dashboards",
            "audit_logs",
        }
        metadata = initial_metadata() if expected_revision == INITIAL else Base.metadata
        record(
            "schema_reference",
            {
                "revision": expected_revision,
                "source": "historical upgrade" if expected_revision == INITIAL else "current ORM",
            },
        )
        assert set(actual) == set(metadata.tables) == expected_tables
        assert sum(len(v["foreign_keys"]) for v in actual.values()) == 15
        assert sum(len(v["checks"]) for v in actual.values()) == 1
        assert sum(len(v["unique"]) for v in actual.values()) == (
            4 if expected_revision == INITIAL else 5
        )
        explicit_indexes = {
            "ix_audit_logs_user_created",
            "ix_dashboards_owner_updated",
            "ix_sessions_user_expires",
            "ix_agent_tasks_session_created",
            "ix_agent_tasks_status",
            "ix_messages_session_created",
            "ix_reports_task_created",
            "ix_task_events_task_id",
            "ix_task_steps_task_status",
        }
        assert explicit_indexes <= {i["name"] for v in actual.values() for i in v["indexes"]}
        for name, table in metadata.tables.items():
            data = actual[name]
            expected_columns = list(table.columns)
            reflected_columns = {c["name"]: c for c in data["columns"]}
            assert set(reflected_columns) == {c.name for c in expected_columns}
            for column in expected_columns:
                reflected = reflected_columns[column.name]
                assert (
                    str(column.type.compile(dialect=mysql.dialect())).lower() == reflected["type"]
                ), (name, column.name)
                assert column.nullable == reflected["nullable"], (name, column.name)
                expected_default = normalize_default(
                    cast(Any, column.server_default).arg if column.server_default else None
                )
                assert expected_default == reflected["default"], (
                    name,
                    column.name,
                    expected_default,
                    reflected,
                )
                expected_auto = column.autoincrement is True or (
                    column.autoincrement == "auto"
                    and column.primary_key
                    and len(table.primary_key.columns) == 1
                    and "bigint" in reflected["type"]
                )
                assert bool(expected_auto) == bool(reflected["autoincrement"]), (name, column.name)
            assert data["pk"]["constrained_columns"] == [c.name for c in table.primary_key.columns]
            expected_unique = {
                str(c.name): [x.name for x in c.columns]
                for c in table.constraints
                if isinstance(c, UniqueConstraint)
            }
            assert {u["name"]: u["column_names"] for u in data["unique"]} == expected_unique
            expected_fk = {
                str(fk.name): (
                    [e.parent.name for e in fk.elements],
                    fk.referred_table.name,
                    [e.column.name for e in fk.elements],
                    (fk.ondelete or "RESTRICT").upper(),
                )
                for fk in table.foreign_key_constraints
            }
            reflected_fk = {
                fk["name"]: (
                    fk["constrained_columns"],
                    fk["referred_table"],
                    fk["referred_columns"],
                    fk.get("options", {}).get("ondelete", "RESTRICT").upper(),
                )
                for fk in data["foreign_keys"]
            }
            assert expected_fk == reflected_fk, name
            for index in table.indexes:
                assert any(
                    i["name"] == index.name
                    and i["column_names"] == [c.name for c in index.columns]
                    and bool(i["unique"]) == index.unique
                    for i in data["indexes"]
                ), name
            expected_checks = {
                str(c.name) for c in table.constraints if isinstance(c, CheckConstraint)
            }
            assert {c["name"] for c in data["checks"]} == expected_checks
            if expected_checks:
                assert (
                    "step_id" in data["checks"][0]["sqltext"]
                    and "<>" in data["checks"][0]["sqltext"]
                )
            options = data["options"]
            assert options.get("mysql_engine") == "InnoDB"
            assert options.get("mysql_collate") == "utf8mb4_0900_ai_ci"
        return actual


class CleanupError(RuntimeError):
    """Cleanup was refused or failed; preserve ownership evidence."""


def require_entry() -> Path:
    if os.environ.get("STEP10_EXECUTE") != "isolated-mysql-8.4":
        raise ValueError("Explicit migration launcher required; no Docker or DB access attempted")
    raw_root = os.environ.get("STEP10_EVIDENCE_ROOT")
    if not raw_root:
        raise ValueError("Explicit external evidence directory required")
    root = Path(raw_root).resolve()
    if (
        not root.is_absolute()
        or not root.is_dir()
        or root == BACKEND.parent
        or BACKEND.parent in root.parents
    ):
        raise ValueError("Existing external evidence directory required")
    return root


def docker(
    arguments: list[str], *, timeout: float = 60, **kwargs: Any
) -> subprocess.CompletedProcess[bytes]:
    if {"text", "encoding", "errors", "universal_newlines"} & kwargs.keys():
        raise ValueError("Docker output must remain raw bytes")
    return subprocess.run(
        ["docker", *arguments], capture_output=True, timeout=timeout, check=False, **kwargs
    )


def docker_diagnostic(result: subprocess.CompletedProcess[bytes], stage: str, detail: str) -> str:
    arguments = result.args if isinstance(result.args, list) else []
    command = arguments[1] if len(arguments) > 1 else "unknown"
    if command not in {"inspect", "image", "create", "start", "exec", "rm", "container"}:
        command = "unknown"
    return f"Docker command={command} exit_code={result.returncode} stage={stage}: {detail}"


def docker_text(result: subprocess.CompletedProcess[bytes], stage: str = "text") -> str:
    if result.returncode:
        raise ValueError(docker_diagnostic(result, stage, "command failed; output omitted"))
    try:
        return result.stdout.decode("utf-8", errors="strict")
    except UnicodeDecodeError:
        raise ValueError(
            docker_diagnostic(result, stage, "invalid UTF-8; output omitted")
        ) from None


def docker_json(result: subprocess.CompletedProcess[bytes]) -> Any:
    docker_text(result, "json-utf8")
    try:
        return json.loads(result.stdout)
    except json.JSONDecodeError as error:
        detail = f"invalid JSON at line={error.lineno} column={error.colno}; output omitted"
        raise ValueError(docker_diagnostic(result, "json-parse", detail)) from None


def inspect_container(result: subprocess.CompletedProcess[bytes]) -> dict[str, Any]:
    value = docker_json(result)
    if not isinstance(value, list) or len(value) != 1 or not isinstance(value[0], dict):
        raise ValueError(docker_diagnostic(result, "inspect-shape", "one container required"))
    return cast(dict[str, Any], value[0])


def validate_cleanup_owner(manifest: Mapping[str, Any], container: Mapping[str, Any]) -> None:
    run = manifest["run_id"]
    if (
        re.fullmatch(r"[a-f0-9]{12}", run) is None
        or re.fullmatch(r"[a-f0-9]{64}", manifest.get("container_id", "")) is None
    ):
        raise ValueError("Exact manifest identity required for cleanup")
    if (
        container.get("Id") != manifest["container_id"]
        or container.get("Name") != "/datainsight-step10-" + run
    ):
        raise ValueError("Cleanup identity mismatch")
    labels = container.get("Config", {}).get("Labels", {}) or {}
    if labels.get("datainsight.step") != "step10" or labels.get("datainsight.run_id") != run:
        raise ValueError("Cleanup ownership mismatch")
    if container.get("Image") != manifest.get("image_id"):
        raise ValueError("Cleanup image mismatch")
    host = container.get("HostConfig", {})
    if host.get("NetworkMode") != "bridge" or "/var/lib/mysql" not in host.get("Tmpfs", {}):
        raise ValueError("Cleanup isolation mismatch")
    if any(m.get("Type") in {"volume", "bind"} for m in container.get("Mounts", [])):
        raise ValueError("Cleanup refuses persistent or host mounts")


class DisposableMySQL:
    def __init__(self, name: str, fault: str | None = None) -> None:
        root = require_entry()
        run = secrets.token_hex(6)
        self.directory = root / run
        self.directory.mkdir()
        self.password = secrets.token_hex(24)
        self.root_password = secrets.token_hex(24)
        self.fault = fault
        self.creation_attempted = False
        self.manifest: dict[str, Any] = {
            "run_id": run,
            "case": name,
            "container_id": "",
            "container_name": f"datainsight-step10-{run}",
            "host": "127.0.0.1",
            "port": 0,
            "database": f"datainsight_migration_test_{run}",
            "user": f"step10_{run}",
            "server_uuid": "",
            "storage": "per-container tmpfs:/var/lib/mysql",
            "network": "bridge",
        }
        self.save()

    def save(self) -> None:
        (self.directory / "manifest.json").write_text(
            json.dumps(self.manifest, indent=2), encoding="utf-8"
        )

    def record(self, kind: str, payload: Any) -> None:
        path = self.directory / "report.json"
        entries = json.loads(path.read_text(encoding="utf-8")) if path.exists() else []
        entries.append({"kind": kind, "payload": payload})
        encoded = json.dumps(entries, indent=2, ensure_ascii=False, default=str)
        for password in (self.password, self.root_password):
            encoded = encoded.replace(password, "<redacted>")
        path.write_text(encoded, encoding="utf-8")
        safe_entries = json.loads(encoded)
        safe_payload = safe_entries[-1]["payload"]
        artifacts = {
            "container_identity": "docker-before.json",
            "identity": "mysql-identity.json",
            "cleanup": "docker-after.json",
        }
        if kind in artifacts:
            (self.directory / artifacts[kind]).write_text(
                json.dumps(safe_payload, indent=2, ensure_ascii=False), encoding="utf-8"
            )
        if kind in {"snapshot", "failure_state", "base_version_state", "schema_reference"}:
            (self.directory / "schema-snapshot.json").write_text(
                json.dumps(
                    [
                        entry
                        for entry in safe_entries
                        if entry["kind"]
                        in {"snapshot", "failure_state", "base_version_state", "schema_reference"}
                    ],
                    indent=2,
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
        if kind in {"command", "alembic_check", "injected_subprocess_failure"}:
            (self.directory / "migration-log.txt").write_text(
                json.dumps(
                    [
                        entry
                        for entry in safe_entries
                        if entry["kind"]
                        in {"command", "alembic_check", "injected_subprocess_failure"}
                    ],
                    indent=2,
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )

    def inspect(self) -> dict[str, Any]:
        result = docker(["inspect", self.manifest["container_id"]])
        return inspect_container(result)

    def start(self) -> None:
        image = docker(["image", "inspect", "mysql:8.4", "--format", "{{.Id}}"])
        self.manifest["image_id"] = docker_text(image, "image-id").strip()
        self.save()
        env = dict(os.environ)
        env.update(
            MYSQL_ROOT_PASSWORD=self.root_password,
            MYSQL_DATABASE=self.manifest["database"],
            MYSQL_USER=self.manifest["user"],
            MYSQL_PASSWORD=self.password,
        )
        cidfile = self.directory / "container.cid"
        try:
            self.creation_attempted = True
            result = docker(
                [
                    "create",
                    "--pull=never",
                    "--cidfile",
                    str(cidfile),
                    "--name",
                    self.manifest["container_name"],
                    "--label",
                    "datainsight.step=step10",
                    "--label",
                    "datainsight.run_id=" + self.manifest["run_id"],
                    "--network",
                    "bridge",
                    "--tmpfs",
                    "/var/lib/mysql:rw,size=1073741824",
                    "-p",
                    "127.0.0.1::3306",
                    "-e",
                    "MYSQL_ROOT_PASSWORD",
                    "-e",
                    "MYSQL_DATABASE",
                    "-e",
                    "MYSQL_USER",
                    "-e",
                    "MYSQL_PASSWORD",
                    "mysql:8.4",
                    "--character-set-server=utf8mb4",
                    "--collation-server=utf8mb4_0900_ai_ci",
                ],
                env=env,
            )
        finally:
            if cidfile.exists():
                self.manifest["container_id"] = cidfile.read_text(encoding="utf-8").strip()
                self.save()
        if result.returncode:
            raise RuntimeError(docker_diagnostic(result, "create", "creation failed; see manifest"))
        validate_cleanup_owner(self.manifest, self.inspect())
        if self.fault == "startup":
            failed = docker(
                ["start", "--step10-injected-invalid-option", self.manifest["container_id"]]
            )
            self.record("injected_startup_failure", {"exit_code": failed.returncode})
            if not failed.returncode:
                raise AssertionError("Startup fault did not fail")
            raise RuntimeError("Injected container startup failure")
        result = docker(["start", self.manifest["container_id"]])
        if result.returncode:
            raise RuntimeError(docker_diagnostic(result, "start", "start failed; output omitted"))
        container = self.inspect()
        ports = container["NetworkSettings"]["Ports"]["3306/tcp"]
        if len(ports) != 1 or ports[0]["HostIp"] != "127.0.0.1":
            raise ValueError("Unsafe allocated endpoint")
        self.manifest["port"] = int(ports[0]["HostPort"])
        self.save()
        validate_container(self.manifest, container)
        self.record(
            "container_identity",
            {
                "id": container["Id"],
                "name": container["Name"],
                "labels": container["Config"]["Labels"],
                "image_id": container["Image"],
                "tmpfs": container["HostConfig"]["Tmpfs"],
                "mounts": container["Mounts"],
                "networks": list(container["NetworkSettings"]["Networks"]),
                "ports": ports,
            },
        )
        deadline = time.monotonic() + 120
        while time.monotonic() < deadline:
            ready = docker(
                [
                    "exec",
                    self.manifest["container_id"],
                    "sh",
                    "-c",
                    READINESS_COMMAND,
                ]
            )
            if ready.returncode == 0:
                self.manifest["server_uuid"] = parse_readiness(
                    docker_text(ready, "mysql-readiness"), self.manifest
                )
                self.save()
                break
            time.sleep(0.5)
        else:
            raise TimeoutError("Dedicated MySQL initialization timed out")
        validate_manifest(self.manifest)
        if self.fault == "connection":
            correct = self.password
            self.password = secrets.token_hex(24)
            try:
                with guarded_connection():
                    raise AssertionError("Connection fault unexpectedly succeeded")
            finally:
                self.password = correct
        assert_schema(None)

    def cleanup(self, inject_failure: bool = False) -> None:
        cid = self.manifest.get("container_id")
        if not cid:
            if self.creation_attempted:
                self.record(
                    "cleanup_error",
                    {"message": "Creation attempted without a recorded full container ID"},
                )
                raise CleanupError(
                    "Cannot prove whether creation completed; no unverified deletion"
                )
            self.record("cleanup", {"status": "no-container-created"})
            return
        try:
            container = self.inspect()
            validate_cleanup_owner(self.manifest, container)
            args = ["rm", "-f", cid]
            if inject_failure:
                args.insert(1, "--step10-injected-invalid-option")
            result = docker(args)
            evidence = {
                "container_id": cid,
                "ownership": "verified",
                "exit_code": result.returncode,
                "injected": inject_failure,
            }
            self.record("cleanup_attempt", evidence)
            if result.returncode:
                raise CleanupError(
                    docker_diagnostic(result, "cleanup", "removal failed; manifest retained")
                )
            remaining = docker(
                [
                    "container",
                    "ls",
                    "-a",
                    "--no-trunc",
                    "--filter",
                    "id=" + cid,
                    "--format",
                    "{{.ID}}",
                ]
            )
            if docker_text(remaining, "cleanup-absence").strip():
                raise CleanupError("Container absence could not be verified")
            evidence.update(absent=True, networks_created=[], persistent_storage_created=[])
            (self.directory / "cleanup.json").write_text(
                json.dumps(evidence, indent=2), encoding="utf-8"
            )
            self.record("cleanup", evidence)
        except Exception as error:
            self.record("cleanup_error", {"type": type(error).__name__, "message": str(error)})
            if isinstance(error, CleanupError):
                raise
            raise CleanupError(
                "Cleanup safety verification failed; no unverified deletion"
            ) from error


@contextmanager
def isolated_mysql(name: str, fault: str | None = None) -> Iterator[DisposableMySQL]:
    resource = DisposableMySQL(name, fault)
    token = CURRENT.set(resource)
    outcome = "passed"
    try:
        resource.start()
        yield resource
    except BaseException as error:
        outcome = "failed"
        resource.record("case_failure", {"type": type(error).__name__, "message": str(error)})
        raise
    finally:
        try:
            resource.cleanup()
        except BaseException:
            outcome = "cleanup_failed"
            raise
        finally:
            resource.record("case_result", {"outcome": outcome})
            (resource.directory / "result.json").write_text(
                json.dumps({"outcome": outcome, "run_id": resource.manifest["run_id"]}),
                encoding="utf-8",
            )
            CURRENT.reset(token)


def alembic_check() -> None:
    with guarded_connection():
        pass
    with tempfile.TemporaryDirectory(prefix="step10-check-") as cwd:
        result = subprocess.run(
            [sys.executable, "-B", "-m", "alembic", "-c", str(BACKEND / "alembic.ini"), "check"],
            cwd=cwd,
            env=controlled_environment(load_manifest()),
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=120,
            check=False,
        )
    record(
        "alembic_check",
        {"exit_code": result.returncode, "stdout": result.stdout, "stderr": result.stderr},
    )
    assert result.returncode == 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Explicit per-case MySQL8.4 migration launcher")
    parser.add_argument("--execute", action="store_true", required=True)
    parser.add_argument("--evidence-root", required=True)
    options, arguments = parser.parse_known_args()
    root = Path(options.evidence_root).resolve()
    if root == BACKEND.parent or BACKEND.parent in root.parents:
        parser.error("Evidence must remain outside the project")
    root.mkdir(parents=True, exist_ok=True)
    env = {
        k: v
        for k, v in os.environ.items()
        if k.upper()
        in {
            "SYSTEMROOT",
            "WINDIR",
            "COMSPEC",
            "PATH",
            "PATHEXT",
            "TEMP",
            "TMP",
            "USERPROFILE",
            "LOCALAPPDATA",
            "APPDATA",
            "DOCKER_HOST",
            "DOCKER_CONTEXT",
            "DOCKER_CONFIG",
        }
    }
    env.update(
        STEP10_EXECUTE="isolated-mysql-8.4",
        STEP10_EVIDENCE_ROOT=str(root),
        PYTHONDONTWRITEBYTECODE="1",
        PYTHONPATH=os.pathsep.join([str(BACKEND / "src"), str(BACKEND / "tests")]),
    )
    if arguments and arguments[0] == "--":
        arguments = arguments[1:]
    if not arguments:
        arguments = [
            str(BACKEND / "tests/integration/test_migration_roundtrip.py"),
            "-m",
            "integration",
        ]
    with tempfile.TemporaryDirectory(prefix="step10-pytest-") as cwd:
        command = [
            sys.executable,
            "-B",
            "-m",
            "pytest",
            "-c",
            str(BACKEND / "pyproject.toml"),
            *arguments,
        ]
        result = subprocess.run(
            command, cwd=cwd, env=env, capture_output=True, text=True, encoding="utf-8", check=False
        )
    (root / ("pytest-" + secrets.token_hex(6) + ".json")).write_text(
        json.dumps(
            {
                "argv": command,
                "exit_code": result.returncode,
                "stdout": result.stdout,
                "stderr": result.stderr,
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    print(result.stdout)
    print(result.stderr, file=sys.stderr)
    return result.returncode


if __name__ == "__main__":
    raise SystemExit(main())
