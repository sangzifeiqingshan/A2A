"""Real multi-Agent E2E receipt: real model, real A2A, real MCP, real MySQL.

Writes a timestamped JSON receipt under demo/logs/. Never prints credentials.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
QUESTION = (
    "分析最近半年各品类与产品的销售表现，指出最值得加推的产品，"
    "并说明退款金额和退款金额率。"
)


def receipt_path(started: dt.datetime) -> Path:
    stamp = started.strftime("%Y%m%dT%H%M%S%fZ")
    return ROOT / "demo/logs" / f"multi-agent-{stamp}.json"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--question", default=QUESTION)
    parser.add_argument("--restore", help="Existing session id: verify persisted history only")
    parser.add_argument("--expect-mode", default="MULTI_AGENT_LLM_MODE")
    args = parser.parse_args()
    state = json.loads((ROOT / "demo/.runtime.json").read_text(encoding="utf-8"))
    started = dt.datetime.now(dt.UTC)
    receipt: dict[str, object] = {
        "started_utc": started.isoformat(),
        "mock": False,
        "question": args.question,
        "expected_mode": args.expect_mode,
        "status": "BLOCKED",
    }
    checks: dict[str, bool] = {}
    with httpx.Client(base_url="http://127.0.0.1:18000", timeout=320, trust_env=False) as client:
        login = client.post(
            "/api/v1/auth/login",
            json={
                "username": state["admin_username"],
                "password": state["admin_password"],
            },
        )
        assert login.status_code == 200, "login failed"
        client.headers["Authorization"] = "Bearer " + login.json()["access_token"]

        agents = client.get("/api/v1/agents").json()
        receipt["agents"] = agents
        checks["three_agents_online"] = agents.get("online") == 3

        if args.restore:
            history = client.get(f"/api/v1/sessions/{args.restore}/messages").json()
            tasks = [
                item["content"]["task_id"]
                for item in history["items"]
                if item["role"] == "assistant"
            ]
            reports = [client.get(f"/api/v1/tasks/{task}").json()["report"] for task in tasks]
            checks["report_persisted"] = bool(reports) and all(reports)
            content = reports[-1]["content"] if reports else {}
            checks["metrics_persisted"] = bool(content.get("metrics"))
            checks["agents_persisted"] = bool(content.get("agents"))
            receipt.update(
                session_id=args.restore,
                history_messages=len(history["items"]),
                restored_reports=len(reports),
                metrics=content.get("metrics"),
                agent_count=len(content.get("agents", [])),
                after_restart=True,
            )
        else:
            session = client.post("/api/v1/sessions", json={})
            assert session.status_code == 201, "session create failed"
            sid = session.json()["id"]
            response = client.post(
                f"/api/v1/sessions/{sid}/messages", json={"content": args.question}
            )
            receipt.update(session_id=sid, http_status=response.status_code)
            assert response.status_code == 200, "analysis request failed"
            task = response.json()
            receipt.update(task_id=task["task_id"], task_status=task["status"])
            report = task.get("report") or {}
            content = report.get("content", {})
            provenance = content.get("provenance", {})
            agents_run = content.get("agents", [])
            metric_keys = {item.get("key") for item in content.get("metrics", [])}
            receipt.update(
                report_id=report.get("id"),
                mode=provenance.get("mode"),
                orchestrator=provenance.get("orchestrator"),
                agents_run=agents_run,
                metrics=content.get("metrics"),
                datasets=[
                    {"title": item.get("title"), "columns": item.get("columns"), "rows": len(item.get("rows", []))}
                    for item in content.get("datasets", [])
                ],
                charts=len(content.get("charts", [])),
                summary=content.get("summary"),
                facts=content.get("facts"),
                limitations=content.get("limitations"),
            )
            checks["task_completed"] = task["status"] == "completed"
            checks["mode_expected"] = provenance.get("mode") == args.expect_mode
            checks["multi_agent"] = len([a for a in agents_run if a.get("status") == "completed"]) >= 2
            checks["real_tool_calls"] = all(
                (a.get("tool_calls") or 0) >= 1
                for a in agents_run
                if a.get("status") == "completed"
            )
            checks["metrics_complete"] = {"paid_sales", "refund_amount", "refund_amount_rate"} <= metric_keys
            checks["datasets"] = len(content.get("datasets", [])) >= 2
            checks["charts"] = len(content.get("charts", [])) >= 1
            history = client.get(f"/api/v1/sessions/{sid}/messages").json()
            receipt["history_messages"] = len(history["items"])
            checks["history_saved"] = len(history["items"]) == 2
    receipt["checks"] = checks
    receipt["status"] = "PASS" if all(checks.values()) else "FAIL"
    receipt["finished_utc"] = dt.datetime.now(dt.UTC).isoformat()
    path = receipt_path(started)
    path.write_text(json.dumps(receipt, ensure_ascii=False, indent=2), encoding="utf-8")
    print(
        json.dumps(
            {
                "status": receipt["status"],
                "evidence": str(path),
                "mode": receipt.get("mode"),
                "failed_checks": [name for name, ok in checks.items() if not ok],
            },
            ensure_ascii=False,
        )
    )
    return 0 if receipt["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
