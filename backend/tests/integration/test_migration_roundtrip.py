"""Destructive tests: only run through migration_support's isolated launcher."""

import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError, OperationalError

from migration_support import (
    BACKEND,
    CURRENT,
    HEAD,
    INITIAL,
    CleanupError,
    alembic_check,
    assert_schema,
    controlled_environment,
    guarded_connection,
    isolated_mysql,
    load_manifest,
    migrate,
    record,
)

pytestmark = pytest.mark.integration


@pytest.fixture(scope="function")
def migration_instance(request):
    with isolated_mysql(request.node.nodeid) as instance:
        yield instance


def test_full_roundtrip(migration_instance):
    assert_schema(None)
    migrate("upgrade", "head", None)
    first = assert_schema(HEAD)
    validate_constraints()
    migrate("downgrade", "base", HEAD)
    assert_schema(None)
    migrate("upgrade", "head", None)
    second = assert_schema(HEAD)
    assert first == second
    migrate("upgrade", "head", HEAD)
    assert second == assert_schema(HEAD)
    migrate_check()


def migrate_check():
    alembic_check()


def test_revision_data_roundtrip(migration_instance):
    assert_schema(None)
    migrate("upgrade", INITIAL, None)
    initial = assert_schema(INITIAL)
    with guarded_connection() as conn:
        conn.execute(
            text(
                "INSERT INTO roles (id,name) VALUES "
                "(71001,'synthetic migration role'),(71002,'second historical role')"
            )
        )
        conn.execute(
            text(
                "INSERT INTO users (id,username,password_hash,status) "
                "VALUES (71001,'synthetic-migration-user','not-a-login-hash',1)"
            )
        )
        conn.execute(
            text(
                "INSERT INTO permissions (id,code,description) "
                "VALUES (71001,'migration:synthetic','synthetic')"
            )
        )
        conn.execute(text("INSERT INTO user_roles VALUES (71001,71001)"))
        conn.execute(text("INSERT INTO role_permissions VALUES (71001,71001)"))
        conn.commit()
    migrate("upgrade", "head", INITIAL)
    assert_schema(HEAD)
    with guarded_connection() as conn:
        assert conn.execute(text("SELECT id,name,code FROM roles ORDER BY id")).all() == [
            (71001, "synthetic migration role", "legacy-71001"),
            (71002, "second historical role", "legacy-71002"),
        ]
        assert conn.scalar(text("SELECT COUNT(*) FROM roles WHERE code IS NULL")) == 0
        assert conn.scalar(text("SELECT COUNT(DISTINCT code) FROM roles")) == 2
        with conn.begin_nested() as nested:
            with pytest.raises(IntegrityError) as error:
                conn.execute(
                    text(
                        "INSERT INTO roles (id,name,code) "
                        "VALUES (71003,'duplicate code','legacy-71001')"
                    )
                )
            assert error.value.orig.args[0] == 1062
            assert "uq_roles_code" in str(error.value.orig)
            nested.rollback()
        with conn.begin_nested() as nested:
            with pytest.raises(IntegrityError) as error:
                conn.execute(
                    text("INSERT INTO roles (id,name,code) VALUES (71003,'null code',NULL)")
                )
            assert error.value.orig.args[0] == 1048
            assert "code" in str(error.value.orig)
            nested.rollback()
        conn.execute(text("UPDATE roles SET code='synthetic-custom-code' WHERE id=71001"))
        conn.commit()
    migrate("downgrade", INITIAL, HEAD)
    assert initial == assert_schema(INITIAL)
    with guarded_connection() as conn:
        assert conn.execute(text("SELECT id,name FROM roles ORDER BY id")).all() == [
            (71001, "synthetic migration role"),
            (71002, "second historical role"),
        ]
        assert conn.execute(text("SELECT * FROM user_roles")).one() == (71001, 71001)
        assert conn.execute(text("SELECT * FROM role_permissions")).one() == (71001, 71001)
    migrate("upgrade", "head", INITIAL)
    assert_schema(HEAD)
    with guarded_connection() as conn:
        assert conn.scalar(text("SELECT code FROM roles WHERE id=71001")) == "legacy-71001"
    record(
        "data_roundtrip",
        {
            "role_id": 71001,
            "name_and_associations_preserved": True,
            "original_code_not_restored": True,
            "regenerated_code": "legacy-71001",
        },
    )
    migrate("downgrade", INITIAL, HEAD)
    assert_schema(INITIAL)
    migrate("downgrade", "base", INITIAL)
    assert_schema(None)
    migrate("upgrade", "head", None)
    assert_schema(HEAD)
    migrate_check()


def validate_constraints():
    from sqlalchemy import CheckConstraint, UniqueConstraint

    from datainsight.models import Base

    sid, tid, step1, step2 = [str(uuid.uuid4()) for _ in range(4)]
    with guarded_connection() as conn:
        transaction = conn.begin()
        rows = {
            "users": {
                "id": 81001,
                "username": "migration-user",
                "password_hash": "synthetic",
                "status": 1,
            },
            "roles": {"id": 81001, "code": "migration-role", "name": "migration-role"},
            "permissions": {
                "id": 81001,
                "code": "migration:permission",
                "description": "synthetic",
            },
            "sessions": {"id": sid, "user_id": 81001, "expires_at": "2030-01-01 00:00:00"},
            "agent_tasks": {
                "id": tid,
                "session_id": sid,
                "created_by": 81001,
                "status": "synthetic",
                "question": {},
                "idempotency_key": "migration-key",
            },
            "messages": {"id": 81001, "session_id": sid, "role": "user", "content": {}},
            "task_steps": {
                "id": step1,
                "task_id": tid,
                "agent_name": "synthetic",
                "status": "synthetic",
            },
            "task_events": {"id": 81001, "task_id": tid, "event_type": "synthetic", "payload": {}},
            "reports": {
                "id": 81001,
                "task_id": tid,
                "title": "synthetic",
                "content": {},
                "status": "synthetic",
            },
            "dashboards": {
                "id": 81001,
                "owner_id": 81001,
                "name": "synthetic",
                "definition": {},
                "status": "synthetic",
            },
            "audit_logs": {
                "id": 81001,
                "user_id": 81001,
                "action": "synthetic",
                "resource_type": "synthetic",
                "resource_id": "synthetic",
                "metadata": {},
            },
            "user_roles": {"user_id": 81001, "role_id": 81001},
            "role_permissions": {"role_id": 81001, "permission_id": 81001},
            "step_dependencies": {"step_id": step2, "depends_on_step_id": step1},
        }
        successes = []
        for table in Base.metadata.sorted_tables:
            if table.name == "step_dependencies":
                conn.execute(
                    Base.metadata.tables["task_steps"]
                    .insert()
                    .values(id=step2, task_id=tid, agent_name="synthetic", status="synthetic")
                )
            conn.execute(table.insert().values(**rows[table.name]))
        for name, table in Base.metadata.tables.items():
            row = rows[name]
            # Duplicate PK is rejected for every table, including composite keys.
            with conn.begin_nested() as nested:
                with pytest.raises(IntegrityError) as error:
                    conn.execute(table.insert().values(**row))
                assert error.value.orig.args[0] == 1062
                assert "PRIMARY" in str(error.value.orig)
                nested.rollback()
            successes.append(f"pk:{name}")
            for constraint in table.constraints:
                if isinstance(constraint, UniqueConstraint):
                    candidate = dict(row)
                    candidate["id"] = str(uuid.uuid4()) if isinstance(row.get("id"), str) else 82001
                    # Vary other UNIQUE fields so this specific constraint is exercised.
                    for other in table.constraints:
                        if isinstance(other, UniqueConstraint) and other != constraint:
                            for column in other.columns:
                                candidate[column.name] = "unique-other-" + uuid.uuid4().hex[:8]
                    with conn.begin_nested() as nested:
                        with pytest.raises(IntegrityError) as error:
                            conn.execute(table.insert().values(**candidate))
                        assert error.value.orig.args[0] == 1062
                        assert str(constraint.name) in str(error.value.orig)
                        nested.rollback()
                    successes.append(f"unique:{constraint.name}")
                if isinstance(constraint, CheckConstraint):
                    with conn.begin_nested() as nested:
                        with pytest.raises((IntegrityError, OperationalError)) as error:
                            conn.execute(
                                table.insert().values(step_id=step1, depends_on_step_id=step1)
                            )
                        assert error.value.orig.args[0] in {3819, 4025}
                        assert str(constraint.name) in str(error.value.orig)
                        nested.rollback()
                    successes.append(f"check:{constraint.name}")
            for fk in table.foreign_key_constraints:
                candidate = dict(row)
                if "id" in candidate:
                    candidate["id"] = (
                        str(uuid.uuid4()) if isinstance(candidate["id"], str) else 83001
                    )
                for unique in table.constraints:
                    if isinstance(unique, UniqueConstraint):
                        for column in unique.columns:
                            candidate[column.name] = "fk-test-" + uuid.uuid4().hex[:8]
                for element in fk.elements:
                    candidate[element.parent.name] = (
                        str(uuid.uuid4()) if isinstance(row[element.parent.name], str) else 99999999
                    )
                with conn.begin_nested() as nested:
                    with pytest.raises(IntegrityError) as error:
                        conn.execute(table.insert().values(**candidate))
                    assert error.value.orig.args[0] == 1452
                    assert str(fk.name) in str(error.value.orig)
                    nested.rollback()
                successes.append(f"fk:{fk.name}")
        with conn.begin_nested() as nested:
            with pytest.raises(IntegrityError) as error:
                conn.execute(
                    text(
                        "INSERT INTO users (id,username,password_hash,status) "
                        "VALUES (84001,NULL,'synthetic',1)"
                    )
                )
            assert error.value.orig.args[0] == 1048
            assert "username" in str(error.value.orig)
            nested.rollback()
        successes.append("not_null:users.username")
        # Restrict and cascade actions use only synthetic records.
        with conn.begin_nested() as nested:
            with pytest.raises(IntegrityError) as error:
                conn.execute(text("DELETE FROM users WHERE id=81001"))
            assert error.value.orig.args[0] == 1451
            assert "users" in str(error.value.orig)
            nested.rollback()
        conn.execute(text("DELETE FROM roles WHERE id=81001"))
        assert conn.scalar(text("SELECT COUNT(*) FROM user_roles")) == 0
        assert conn.scalar(text("SELECT COUNT(*) FROM role_permissions")) == 0
        successes.extend(["delete:restrict", "delete:cascade"])
        transaction.rollback()
        record("constraints", successes)


@pytest.mark.parametrize("fault", ["startup", "connection", "subprocess", "assertion", "cleanup"])
def test_failure_cleanup(fault):
    import subprocess
    import sys
    import tempfile

    if fault in {"startup", "connection"}:
        error_type = RuntimeError if fault == "startup" else OperationalError
        with pytest.raises(error_type):
            with isolated_mysql("fault:" + fault, fault=fault):
                pytest.fail("Fault was not activated")
        return
    if fault == "assertion":
        with pytest.raises(AssertionError, match="deliberate isolated assertion"):
            with isolated_mysql("fault:assertion"):
                assert_schema(None)
                raise AssertionError("deliberate isolated assertion")
        with isolated_mysql("after-assertion-failure"):
            assert_schema(None)
        return
    with isolated_mysql("fault:" + fault) as instance:
        if fault == "cleanup":
            # Expected command failure remains visible. The context's finally performs
            # a separately recorded, identity-checked recovery using the same manifest.
            with isolated_mysql("cleanup-independent-survivor") as survivor:
                assert survivor.manifest["container_id"] != instance.manifest["container_id"]
                assert survivor.manifest["server_uuid"] != instance.manifest["server_uuid"]
                token = CURRENT.set(instance)
                try:
                    with pytest.raises(CleanupError, match="removal failed"):
                        instance.cleanup(inject_failure=True)
                finally:
                    CURRENT.reset(token)
                assert_schema(None)
                record(
                    "survived_other_cleanup_failure",
                    {
                        "other_container_id": instance.manifest["container_id"],
                        "own_container_id": survivor.manifest["container_id"],
                    },
                )
            assert_schema(None)
        else:
            with tempfile.TemporaryDirectory(prefix="step10-fault-") as cwd:
                result = subprocess.run(
                    [
                        sys.executable,
                        "-B",
                        "-m",
                        "alembic",
                        "-c",
                        str(BACKEND / "alembic.ini"),
                        "step10-invalid-command",
                    ],
                    cwd=cwd,
                    env=controlled_environment(load_manifest()),
                    capture_output=True,
                    text=True,
                    timeout=120,
                    check=False,
                )
            record(
                "injected_subprocess_failure",
                {"exit_code": result.returncode, "stderr": result.stderr},
            )
            assert result.returncode != 0
            assert_schema(None)
