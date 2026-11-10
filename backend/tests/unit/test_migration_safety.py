import json
import subprocess
from copy import deepcopy
from pathlib import Path

import pytest

from migration_support import (
    CURRENT,
    CleanupError,
    DisposableMySQL,
    container_guard,
    controlled_environment,
    docker,
    docker_json,
    docker_text,
    inspect_container,
    require_entry,
    validate_cleanup_owner,
    validate_container,
    validate_manifest,
)


def manifest():
    run = "a123456789ab"
    return {
        "run_id": run,
        "container_id": "a" * 64,
        "container_name": f"datainsight-step10-{run}",
        "host": "127.0.0.1",
        "port": 23456,
        "database": f"datainsight_migration_test_{run}",
        "user": f"step10_{run}",
        "server_uuid": "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
    }


@pytest.mark.parametrize(
    "key,value",
    [
        ("host", "localhost"),
        ("host", "example.com"),
        ("port", 13306),
        ("port", "23456"),
        ("database", "datainsight_platform"),
        ("user", "root"),
        ("container_id", "short"),
        ("run_id", "../bad"),
        ("server_uuid", ""),
    ],
)
def test_reject_unsafe_manifest(key, value):
    data = manifest()
    data[key] = value
    with pytest.raises(ValueError):
        validate_manifest(data)


def test_missing_manifest_field_rejected():
    data = manifest()
    del data["port"]
    with pytest.raises(ValueError):
        validate_manifest(data)


def test_container_guard_rejects_ownership_mounts_network_and_port():
    data = manifest()
    container = {
        "Id": data["container_id"],
        "Name": "/" + data["container_name"],
        "Config": {"Labels": {"datainsight.step": "step10", "datainsight.run_id": data["run_id"]}},
        "State": {"Running": True},
        "HostConfig": {"Tmpfs": {"/var/lib/mysql": "rw"}},
        "Mounts": [],
        "NetworkSettings": {
            "Networks": {"bridge": {}},
            "Ports": {"3306/tcp": [{"HostIp": "127.0.0.1", "HostPort": "23456"}]},
        },
    }
    validate_container(data, container)
    for key, value in [
        ("Id", "b" * 64),
        ("Mounts", [{"Type": "volume"}]),
        ("Config", {"Labels": {}}),
        ("NetworkSettings", {"Networks": {"datainsight-network": {}}}),
    ]:
        bad = deepcopy(container)
        bad[key] = value
        with pytest.raises(ValueError):
            validate_container(data, bad)


def test_explicit_entry_rejects_without_side_effect(monkeypatch):
    monkeypatch.delenv("STEP10_EXECUTE", raising=False)
    with pytest.raises(ValueError, match="Explicit migration launcher"):
        require_entry()


def test_entry_rejects_project_evidence(monkeypatch):
    from migration_support import BACKEND

    monkeypatch.setenv("STEP10_EXECUTE", "isolated-mysql-8.4")
    monkeypatch.setenv("STEP10_EVIDENCE_ROOT", str(BACKEND))
    with pytest.raises(ValueError, match="external evidence"):
        require_entry()


def cleanup_container(data):
    return {
        "Id": data["container_id"],
        "Name": "/" + data["container_name"],
        "Config": {"Labels": {"datainsight.step": "step10", "datainsight.run_id": data["run_id"]}},
        "Image": data["image_id"],
        "HostConfig": {"NetworkMode": "bridge", "Tmpfs": {"/var/lib/mysql": "rw"}},
        "Mounts": [],
    }


def test_cleanup_rejects_other_case_without_delete(monkeypatch, tmp_path):
    data = manifest()
    data["image_id"] = "sha256:" + "c" * 64
    resource = object.__new__(DisposableMySQL)
    resource.manifest = data
    resource.directory = tmp_path
    resource.password = "unit-test-only-placeholder"
    resource.root_password = "unit-root-placeholder"
    other = cleanup_container(data)
    other["Id"] = "b" * 64
    monkeypatch.setattr(resource, "inspect", lambda: other)
    calls = []
    monkeypatch.setattr("migration_support.docker", lambda args, **kw: calls.append(args))
    with pytest.raises(CleanupError, match="safety verification failed"):
        resource.cleanup()
    assert calls == []
    assert (tmp_path / "report.json").exists()


@pytest.mark.parametrize(
    "field,value",
    [
        ("Image", "wrong-image"),
        ("Mounts", [{"Type": "bind"}]),
        ("Config", {"Labels": {}}),
        ("HostConfig", {"NetworkMode": "project-network", "Tmpfs": {"/var/lib/mysql": "rw"}}),
    ],
)
def test_cleanup_owner_rejects_unsafe_resources(field, value):
    data = manifest()
    data["image_id"] = "sha256:" + "c" * 64
    container = cleanup_container(data)
    validate_cleanup_owner(data, container)
    container[field] = value
    with pytest.raises(ValueError):
        validate_cleanup_owner(data, container)


def test_controlled_environment_is_case_bound(monkeypatch):
    first = manifest()
    resource = object.__new__(DisposableMySQL)
    resource.manifest = first
    resource.password = "unit-only-not-a-credential"
    resource.directory = Path("isolated")
    token = CURRENT.set(resource)
    try:
        monkeypatch.setenv("MYSQL_DATABASE", "datainsight_platform")
        monkeypatch.setenv("MYSQL_PASSWORD", "must-not-be-inherited")
        monkeypatch.setenv("OPENAI_API_KEY", "must-not-be-inherited")
        env = controlled_environment(first)
        assert env["MYSQL_DATABASE"] == first["database"]
        assert env["MYSQL_PASSWORD"] == resource.password
        assert "OPENAI_API_KEY" not in env
        assert "STEP10_EXECUTE" not in env
        second = dict(first, server_uuid="bbbbbbbb-bbbb-cccc-dddd-eeeeeeeeeeee")
        with pytest.raises(ValueError, match="Cross-case"):
            controlled_environment(second)
    finally:
        CURRENT.reset(token)


@pytest.mark.parametrize(
    "value",
    ["ascii", r"C:\Users\example\folder", r"C:\Users\刘成龙\测试目录", r"one\two\three"],
)
def test_docker_json_bytes_preserve_paths_under_cp936(monkeypatch, value):
    monkeypatch.setattr("locale.getpreferredencoding", lambda *args: "cp936")
    monkeypatch.setattr("locale.getencoding", lambda: "cp936")
    raw = json.dumps({"path": value}, ensure_ascii=False).encode("utf-8")

    def run(arguments, **kwargs):
        assert "text" not in kwargs
        assert "encoding" not in kwargs
        assert "errors" not in kwargs
        return subprocess.CompletedProcess(arguments, 0, raw, b"")

    monkeypatch.setattr("migration_support.subprocess.run", run)
    result = docker(["inspect", "a" * 64])
    assert result.stdout is raw
    assert docker_json(result) == {"path": value}


def test_docker_json_legal_escapes_are_preserved():
    # Deliberate JSON escape syntax is the input contract under test.
    raw = rb'{"value":"line\n\t\"quote\"\\slash\u4e2d"}'
    result = subprocess.CompletedProcess(["docker", "inspect", "a" * 64], 0, raw, b"")
    assert docker_json(result) == {"value": 'line\n\t"quote"\\slash中'}


@pytest.mark.parametrize(
    "raw,stage",
    [(b'{"value":"\xff"}', "json-utf8"), (b'{"secret":"do-not-expose",}', "json-parse")],
)
def test_docker_json_invalid_output_fails_with_safe_diagnostic(raw, stage):
    result = subprocess.CompletedProcess(
        ["docker", "inspect", "a" * 64], 0, raw, b"stderr-secret-do-not-expose"
    )
    with pytest.raises(ValueError) as error:
        docker_json(result)
    message = str(error.value)
    assert "command=inspect" in message
    assert "exit_code=0" in message
    assert f"stage={stage}" in message
    assert "do-not-expose" not in message
    if stage == "json-parse":
        assert "line=1" in message
        assert "column=" in message


def test_docker_nonzero_output_does_not_become_identity():
    result = subprocess.CompletedProcess(
        ["docker", "inspect", "a" * 64],
        7,
        b'[{"Id":"secret-do-not-expose"}]',
        b"stderr-secret-do-not-expose",
    )
    with pytest.raises(ValueError, match="exit_code=7") as error:
        inspect_container(result)
    assert "stage=json-utf8" in str(error.value)
    assert "do-not-expose" not in str(error.value)


@pytest.mark.parametrize("raw", [b"{}", b"[]", b"[{},{}]", b"[null]"])
def test_docker_inspect_shape_is_fail_closed(raw):
    result = subprocess.CompletedProcess(["docker", "inspect", "a" * 64], 0, raw, b"")
    with pytest.raises(ValueError, match="stage=inspect-shape"):
        inspect_container(result)


def test_docker_text_is_strict_utf8_and_not_json():
    result = subprocess.CompletedProcess(
        ["docker", "image", "inspect"], 0, "镜像标识".encode(), b""
    )
    assert docker_text(result, "image-id") == "镜像标识"
    result = subprocess.CompletedProcess(["docker", "image", "inspect"], 0, b"\xff", b"")
    with pytest.raises(ValueError, match="stage=image-id"):
        docker_text(result, "image-id")


@pytest.mark.parametrize(
    "option,value", [("text", True), ("encoding", "cp936"), ("errors", "ignore")]
)
def test_docker_rejects_text_mode_override_before_execution(monkeypatch, option, value):
    calls = []
    monkeypatch.setattr("migration_support.subprocess.run", lambda *args, **kw: calls.append(args))
    with pytest.raises(ValueError, match="raw bytes"):
        docker(["inspect", "a" * 64], **{option: value})
    assert calls == []


def test_container_guard_uses_bytes_json_boundary(monkeypatch):
    data = manifest()
    container = {
        "Id": data["container_id"],
        "Name": "/" + data["container_name"],
        "Config": {"Labels": {"datainsight.step": "step10", "datainsight.run_id": data["run_id"]}},
        "State": {"Running": True},
        "HostConfig": {"Tmpfs": {"/var/lib/mysql": "rw"}},
        "Mounts": [],
        "NetworkSettings": {
            "Networks": {"bridge": {}},
            "Ports": {"3306/tcp": [{"HostIp": "127.0.0.1", "HostPort": str(data["port"])}]},
        },
        "LogPath": r"C:\Users\刘成龙\容器日志",
    }
    raw = json.dumps([container], ensure_ascii=False).encode()

    def run(arguments, **kwargs):
        assert "text" not in kwargs
        assert arguments == ["docker", "inspect", data["container_id"]]
        return subprocess.CompletedProcess(arguments, 0, raw, b"")

    monkeypatch.setattr("migration_support.subprocess.run", run)
    container_guard(data)


def test_cleanup_uses_bytes_json_boundary_and_exact_id(monkeypatch, tmp_path):
    data = manifest()
    data["image_id"] = "sha256:" + "c" * 64
    container = cleanup_container(data)
    container["LogPath"] = r"C:\Users\刘成龙\容器日志"
    raw = json.dumps([container], ensure_ascii=False).encode()
    resource = object.__new__(DisposableMySQL)
    resource.manifest = data
    resource.directory = tmp_path
    resource.password = "unit-only-password"
    resource.root_password = "unit-only-root-password"
    calls = []

    def run(arguments, **kwargs):
        assert "text" not in kwargs
        calls.append(arguments)
        if arguments[1] == "inspect":
            return subprocess.CompletedProcess(arguments, 0, raw, b"")
        if arguments[1] == "rm":
            assert arguments == ["docker", "rm", "-f", data["container_id"]]
        else:
            assert arguments[1:3] == ["container", "ls"]
            assert "id=" + data["container_id"] in arguments
        return subprocess.CompletedProcess(arguments, 0, b"", b"")

    monkeypatch.setattr("migration_support.subprocess.run", run)
    resource.cleanup()
    assert len(calls) == 3
    evidence = json.loads((tmp_path / "cleanup.json").read_text(encoding="utf-8"))
    assert evidence["absent"] is True
    assert evidence["exit_code"] == 0


@pytest.mark.parametrize(
    "output",
    [
        "uuid\t8.4.13",
        "uuid\t8.4.13\tdatabase\tuser@%",
        "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee\t8.0.40\tdatainsight_migration_test_a123456789ab\tstep10_a123456789ab@%",
        "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee\t8.4.13\twrong\tstep10_a123456789ab@%",
        "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee\t8.4.13\tdatainsight_migration_test_a123456789ab\troot@localhost",
    ],
)
def test_readiness_rejects_incomplete_or_wrong_identity(output):
    from migration_support import parse_readiness

    with pytest.raises(ValueError, match="identity"):
        parse_readiness(output, manifest())


def test_readiness_query_and_parser_use_four_dedicated_account_columns():
    from migration_support import READINESS_COMMAND, READINESS_SQL, parse_readiness

    data = manifest()
    assert READINESS_SQL == "SELECT @@server_uuid, VERSION(), DATABASE(), CURRENT_USER()"
    assert READINESS_SQL in READINESS_COMMAND
    assert '-u"$MYSQL_USER" "$MYSQL_DATABASE"' in READINESS_COMMAND
    assert 'MYSQL_PWD="$MYSQL_PASSWORD"' in READINESS_COMMAND
    assert "ROOT" not in READINESS_COMMAND
    assert (
        parse_readiness(
            f"{data['server_uuid']}\t8.4.13\t{data['database']}\t{data['user']}@%\n", data
        )
        == data["server_uuid"]
    )


def test_initial_schema_reference_comes_from_historical_upgrade():
    from migration_support import initial_metadata

    metadata = initial_metadata()
    assert len(metadata.tables) == 14
    assert "code" not in metadata.tables["roles"].c
    assert any(
        index.name == "ix_task_steps_task_status"
        and [column.name for column in index.columns] == ["task_id", "status"]
        for index in metadata.tables["task_steps"].indexes
    )
