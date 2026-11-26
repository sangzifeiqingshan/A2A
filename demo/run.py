"""One-command local demo. Creates only owned demo resources, never existing Redis."""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
DEMO = ROOT / "demo"
RUNTIME = DEMO / ".runtime.json"
PYTHON = ROOT / "backend" / ".venv" / "Scripts" / "python.exe"
LABEL = "datainsight.demo.owner"


def credentials() -> dict:
    if RUNTIME.exists():
        return json.loads(RUNTIME.read_text(encoding="utf-8"))
    state = {
        "owner": secrets.token_hex(12),
        "container": "datainsight-demo-" + secrets.token_hex(4),
        "mysql_port": 23306,
        "root_password": secrets.token_urlsafe(32),
        "app_password": secrets.token_urlsafe(32),
        "business_password": secrets.token_urlsafe(32),
        "jwt_secret": secrets.token_urlsafe(48),
        "admin_username": "demo_admin",
        "admin_password": secrets.token_urlsafe(18),
        "processes": {},
    }
    save(state)
    return state


def _current_windows_user() -> str:
    """whoami prints in the OEM/ANSI codepage; decode it without mangling non-ASCII names."""
    result = subprocess.run(["whoami"], capture_output=True)
    if result.returncode:
        raise RuntimeError("Cannot determine the current Windows account for file protection")
    for encoding in ("mbcs", "utf-8"):
        try:
            name = result.stdout.decode(encoding).strip()
        except (UnicodeDecodeError, LookupError):
            continue
        if name and "\ufffd" not in name:
            return name
    raise RuntimeError("Cannot decode the current Windows account name")


def save(state: dict) -> None:
    RUNTIME.write_text(json.dumps(state, indent=2), encoding="utf-8")
    if os.name == "nt":
        # This is a new demo secret file, not an original incident snapshot.
        who = _current_windows_user()
        subprocess.run(
            ["icacls", str(RUNTIME), "/inheritance:r", "/grant:r", f"{who}:(F)"],
            check=True, capture_output=True,
        )


def env_for(state: dict) -> dict[str, str]:
    env = os.environ.copy()
    if state.get("model") and not env.get("OPENAI_MODEL"):
        env["OPENAI_MODEL"] = state["model"]
    if state.get("model_base_url"):
        env["OPENAI_BASE_URL"] = state["model_base_url"]
    if state.get("model_timeout"):
        env["LLM_TIMEOUT"] = str(state["model_timeout"])
    env.update({
        "PYTHONDONTWRITEBYTECODE": "1", "PYTHONUTF8": "1",
        "PYTHONPATH": str(ROOT / "backend" / "src"),
        "MYSQL_HOST": "127.0.0.1", "MYSQL_PORT": str(state["mysql_port"]),
        "MYSQL_DATABASE": "datainsight_demo_platform", "MYSQL_USER": "demo_app",
        "MYSQL_PASSWORD": state["app_password"], "JWT_SECRET_KEY": state["jwt_secret"],
        "INITIAL_ADMIN_USERNAME": state["admin_username"],
        "INITIAL_ADMIN_PASSWORD": state["admin_password"],
        "APP_ENV": "demo", "APP_DEBUG": "false", "APP_PORT": "18000",
        "BUSINESS_MYSQL_HOST": "127.0.0.1", "BUSINESS_MYSQL_PORT": str(state["mysql_port"]),
        "BUSINESS_MYSQL_DATABASE": "datainsight_demo_business",
        "BUSINESS_MYSQL_USER": "commerce_reader",
        "BUSINESS_MYSQL_PASSWORD": state["business_password"],
        "MCP_URL": "http://127.0.0.1:8765/mcp",
        "A2A_URL": "http://127.0.0.1:8766",
        "A2A_AGENTS": json.dumps(
            [
                {"key": "sales", "url": "http://127.0.0.1:8766"},
                {"key": "product", "url": "http://127.0.0.1:8767"},
                {"key": "refund", "url": "http://127.0.0.1:8768"},
            ]
        ),
    })
    return env


def checked(args: list[str], *, cwd: Path = ROOT, env: dict | None = None) -> None:
    result = subprocess.run(args, cwd=cwd, env=env, capture_output=True)
    if result.returncode:
        # Do not print potentially secret-bearing subprocess output.
        raise RuntimeError(f"Command failed ({result.returncode}): {Path(args[0]).name}")


def provision(state: dict) -> None:
    inspect = subprocess.run(
        ["docker", "inspect", "--format", '{{index .Config.Labels "' + LABEL + '"}}', state["container"]],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    if inspect.returncode == 0:
        if inspect.stdout.strip() != state["owner"]:
            raise RuntimeError("Demo container ownership mismatch")
        status = subprocess.run(
            ["docker", "inspect", "--format", "{{.State.Running}}", state["container"]],
            capture_output=True, text=True, encoding="utf-8", errors="replace", check=True,
        )
        if status.stdout.strip() != "true":
            checked(["docker", "start", state["container"]])
    else:
        with socket.socket() as sock:
            if sock.connect_ex(("127.0.0.1", state["mysql_port"])) == 0:
                raise RuntimeError("Demo MySQL port already used; refusing to replace another service")
        envfile = DEMO / ".mysql.env"
        envfile.write_text("MYSQL_ROOT_PASSWORD=" + state["root_password"] + "\n", encoding="utf-8")
        try:
            checked([
                "docker", "run", "-d", "--name", state["container"],
                "--label", LABEL + "=" + state["owner"],
                "--publish", f"127.0.0.1:{state['mysql_port']}:3306",
                "--env-file", str(envfile), "mysql:8.4",
                "--character-set-server=utf8mb4", "--collation-server=utf8mb4_0900_ai_ci",
            ])
        finally:
            envfile.unlink(missing_ok=True)
    import pymysql
    connection = None
    for _ in range(40):
        try:
            connection = pymysql.connect(
                host="127.0.0.1", port=state["mysql_port"], user="root",
                password=state["root_password"], charset="utf8mb4", connect_timeout=2,
            )
            break
        except pymysql.Error:
            time.sleep(1)
    if connection is None:
        raise RuntimeError("Owned demo MySQL did not become ready")
    with connection:
        with connection.cursor() as cur:
            for database in ("datainsight_demo_platform", "datainsight_demo_business"):
                cur.execute(f"CREATE DATABASE IF NOT EXISTS `{database}` CHARACTER SET utf8mb4")
            for user, password in (("demo_app", state["app_password"]), ("commerce_reader", state["business_password"])):
                cur.execute(f"CREATE USER IF NOT EXISTS '{user}'@'%%' IDENTIFIED BY %s", (password,))
            cur.execute("GRANT ALL ON datainsight_demo_platform.* TO 'demo_app'@'%'")
            cur.execute("GRANT SELECT ON datainsight_demo_business.* TO 'commerce_reader'@'%'")
        connection.commit()
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import URL
    env = env_for(state)
    checked([str(PYTHON), "-B", "-m", "alembic", "upgrade", "head"], cwd=ROOT / "backend", env=env)
    business_url = URL.create(
        "mysql+pymysql", username="root", password=state["root_password"],
        host="127.0.0.1", port=state["mysql_port"], database="datainsight_demo_business",
    )
    os.environ["DEMO_BUSINESS_MIGRATION_URL"] = business_url.render_as_string(hide_password=False)
    cfg = Config()
    cfg.set_main_option("script_location", str(DEMO / "migrations"))
    command.upgrade(cfg, "head")
    conn = pymysql.connect(
        host="127.0.0.1", port=state["mysql_port"], user="root", password=state["root_password"],
        database="datainsight_demo_business", charset="utf8mb4",
    )
    sys.path.insert(0, str(DEMO))
    import seed_business

    try:
        counts = seed_business.seed(conn, reset=False)
        print("business seed:", counts)
    finally:
        conn.close()
    checked([str(PYTHON), "-B", "-m", "datainsight.cli.init_platform", "seed"], cwd=ROOT / "backend", env=env)
    print("Initialized isolated demo MySQL, Alembic schemas, read-only business account and synthetic data.")


def service_specs() -> dict[str, tuple[int, list[str], Path, str | None]]:
    """name -> (port, argv, cwd, agent profile). Shared by start and single-service serve."""
    return {
        "mcp": (8765, [str(PYTHON), "-B", "-m", "datainsight.integrations.mcp"], ROOT / "backend", None),
        "a2a": (8766, [str(PYTHON), "-B", "-m", "datainsight.integrations.a2a"], ROOT / "backend", "sales"),
        "a2a_product": (8767, [str(PYTHON), "-B", "-m", "datainsight.integrations.a2a"], ROOT / "backend", "product"),
        "a2a_refund": (8768, [str(PYTHON), "-B", "-m", "datainsight.integrations.a2a"], ROOT / "backend", "refund"),
        "api": (18000, [str(PYTHON), "-B", "-m", "uvicorn", "datainsight.main:app", "--host", "127.0.0.1", "--port", "18000"], ROOT / "backend", None),
        "web": (5175, ["node", str(ROOT / "frontend" / "node_modules" / "vite" / "bin" / "vite.js"), "--host", "127.0.0.1", "--port", "5175", "--strictPort"], ROOT / "frontend", None),
    }


def _pid_alive(pid: int) -> bool:
    """判断记录的 PID 是否仍存活（Windows 用 GetExitCodeProcess，STILL_ACTIVE=259）。"""
    if pid <= 0:
        return False
    if os.name != "nt":
        try:
            os.kill(pid, 0)
            return True
        except OSError:
            return False
    import ctypes

    handle = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)
    if not handle:
        return False
    code = ctypes.c_ulong()
    ok = ctypes.windll.kernel32.GetExitCodeProcess(handle, ctypes.byref(code))
    ctypes.windll.kernel32.CloseHandle(handle)
    return bool(ok) and code.value == 259


def _log_tail(name: str, lines: int = 10) -> str:
    """取服务日志末尾若干行，过滤掉可能含连接串/凭据的行后再回显。"""
    path = DEMO / "logs" / f"{name}.log"
    if not path.exists():
        return ""
    try:
        raw = path.read_text(encoding="utf-8", errors="replace").strip().splitlines()
    except OSError:
        return ""
    blocked = ("password", "secret", "token", "://", "@")
    safe = [ln.strip() for ln in raw[-lines:] if ln.strip() and not any(w in ln.lower() for w in blocked)]
    return "\n    ".join(safe[-6:])


def start(state: dict) -> None:
    env = env_for(state)
    services = service_specs()
    (DEMO / "logs").mkdir(exist_ok=True)
    # 上次运行留下的死 PID 会让后面误判成 "already running (adopted)"，
    # 真问题被藏起来；这里先清掉。
    for stale_name, stale_rec in list(state["processes"].items()):
        if not _pid_alive(int(stale_rec.get("pid", 0))):
            state["processes"].pop(stale_name, None)
            print(f"{stale_name}: stale record cleared (pid {stale_rec.get('pid')} is gone)")
    save(state)
    for name, (port, args, cwd, profile) in services.items():
        with socket.socket() as sock:
            if sock.connect_ex(("127.0.0.1", port)) == 0:
                if name in state["processes"]:
                    pids = verify_service(name, port, state["processes"][name])
                    if pids:
                        state["processes"][name]["pid"] = pids[0]
                        save(state)
                    print(f"{name}: already running (adopted); left unchanged")
                    continue
                raise RuntimeError(
                    f"Port {port} is occupied by a non-demo process; refusing to replace it. "
                    f"Run: netstat -ano | findstr :{port}  then stop that PID"
                )
        service_env = dict(env)
        if profile:
            service_env["AGENT_PROFILE"] = profile
            service_env["A2A_PORT"] = str(port)
        with (DEMO / "logs" / f"{name}.log").open("ab") as log:
            process = subprocess.Popen(
                args, cwd=cwd, env=service_env, stdout=log, stderr=log,
                # Detach so the demo keeps running after the launcher window closes.
                creationflags=(
                    subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
                    if os.name == "nt"
                    else 0
                ),
            )
        state["processes"][name] = {"pid": process.pid, "port": port, "started_at": dt.datetime.now(dt.UTC).isoformat()}
        save(state)
        for _ in range(120):
            if process.poll() is not None:
                tail = _log_tail(name)
                detail = f"\n    {tail}" if tail else " (日志为空)"
                raise RuntimeError(f"{name} exited on port {port}:{detail}\n  full log: demo/logs/{name}.log")
            with socket.socket() as sock:
                if sock.connect_ex(("127.0.0.1", port)) == 0:
                    break
            time.sleep(.25)
        else:
            raise RuntimeError(f"{name} did not become ready")
    print("Demo: http://127.0.0.1:5175 ; local login stored in demo/.runtime.json (not printed).")


def verify_service(name: str, port: int, record: dict) -> list[int]:
    """Verify live Windows listener identity, not a stale saved PID."""
    if os.name != "nt":
        raise RuntimeError("Existing listener identity requires manual verification on this OS")
    script = (
        f"$ids=@(Get-NetTCPConnection -State Listen -LocalPort {int(port)} "
        "-ErrorAction Stop | Select-Object -ExpandProperty OwningProcess -Unique); "
        "$items=@(foreach($idValue in $ids){Get-CimInstance Win32_Process "
        "-Filter \"ProcessId=$idValue\" | Select-Object ProcessId,ParentProcessId,CommandLine}); "
        "ConvertTo-Json -InputObject $items"
    )
    result = subprocess.run(["powershell", "-NoProfile", "-Command", script], capture_output=True)
    if result.returncode:
        raise RuntimeError("Cannot verify existing demo listener")
    items = json.loads(result.stdout.decode("utf-8-sig"))
    expected = {
        "mcp": "datainsight.integrations.mcp",
        "a2a": "datainsight.integrations.a2a",
        "a2a_product": "datainsight.integrations.a2a",
        "a2a_refund": "datainsight.integrations.a2a",
        "api": "datainsight.main:app",
        "web": "vite.js",
    }[name]
    pids = []
    for item in items:
        cmd = item.get("CommandLine") or ""
        # The saved PID may be stale after manual restarts; the command line is what
        # actually proves the listener belongs to this demo.
        if expected not in cmd:
            raise RuntimeError("Existing port does not match recorded demo process")
        # 仅凭命令行包含模块名不够：别的解释器（例如系统里另一个 python）
        # 跑同一个模块也会被误认领。这里要求必须是项目自己的 venv。
        if name != "web" and str(PYTHON).lower() not in cmd.lower():
            raise RuntimeError(
                f"Port {port} is held by another interpreter, not the project venv; "
                f"stop that process first: netstat -ano | findstr :{port}"
            )
        pids.append(int(item["ProcessId"]))
    if not pids:
        raise RuntimeError("No verified demo listener found")
    return pids


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["init", "start", "up", "status"], default="up", nargs="?")
    parser.add_argument("--model", help="Persist the selected model name; never pass API keys here")
    parser.add_argument("--model-base-url", help="Explicit owner-provided model endpoint")
    args = parser.parse_args()
    state = credentials()
    if args.model:
        state["model"] = args.model
        save(state)
    if args.model_base_url:
        state["model_base_url"] = args.model_base_url
        save(state)
    if args.action in {"init", "up"}:
        provision(state)
    if args.action in {"start", "up"}:
        start(state)
    if args.action == "status":
        print(json.dumps({"container": state["container"], "mysql_port": state["mysql_port"], "processes": state["processes"]}, indent=2))


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        # Never echo third-party exception text which may contain a DB URL/secret, but do
        # surface our own actionable messages (ports, missing container, stale listeners).
        message = str(exc).strip()
        blocked = ("password", "secret", "token", "://", "@")
        if isinstance(exc, RuntimeError) and message and not any(
            word in message.lower() for word in blocked
        ):
            print(f"Demo action failed: {message}", file=sys.stderr)
        else:
            print(
                f"Demo action failed: {type(exc).__name__}. No credentials printed.",
                file=sys.stderr,
            )
        raise SystemExit(1) from None
