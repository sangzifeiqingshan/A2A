"""Verify asynchronous task submission, polling, cancellation and the richer report.

Covers: 202 + running, progress polling, terminal report fields (execution_status,
evidence, recommendations, metric_issues and metric scope), and cancel behaviour.
"""

from __future__ import annotations

import datetime as dt
import json
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
QUESTION = "分析最近半年各品类与产品的销售表现，并说明退款金额和退款金额率。"


def poll(client: httpx.Client, task_id: str, timeout: float = 320) -> dict:
    deadline = time.monotonic() + timeout
    stages: list[str] = []
    while time.monotonic() < deadline:
        task = client.get(f"/api/v1/tasks/{task_id}").json()
        stage = str((task.get("progress") or {}).get("stage", ""))
        if stage and (not stages or stages[-1] != stage):
            stages.append(stage)
        if task["status"] != "running":
            task["_stages"] = stages
            return task
        time.sleep(1.5)
    raise TimeoutError("task did not finish in time")


def main() -> int:
    state = json.loads((ROOT / "demo/.runtime.json").read_text(encoding="utf-8"))
    started = dt.datetime.now(dt.UTC)
    receipt: dict[str, object] = {"started_utc": started.isoformat(), "mock": False, "status": "BLOCKED"}
    checks: dict[str, bool] = {}
    with httpx.Client(base_url="http://127.0.0.1:18000", timeout=340, trust_env=False) as client:
        login = client.post(
            "/api/v1/auth/login",
            json={"username": state["admin_username"], "password": state["admin_password"]},
        )
        assert login.status_code == 200, "login failed"
        client.headers["Authorization"] = "Bearer " + login.json()["access_token"]
        sid = client.post("/api/v1/sessions", json={}).json()["id"]

        submitted_at = time.monotonic()
        accepted = client.post(
            f"/api/v1/sessions/{sid}/messages",
            json={"content": QUESTION},
            headers={"Prefer": "respond-async"},
        )
        submit_seconds = round(time.monotonic() - submitted_at, 2)
        body = accepted.json()
        checks["accepted_202"] = accepted.status_code == 202
        checks["returned_immediately"] = submit_seconds < 10
        checks["status_running"] = body.get("status") == "running"

        task = poll(client, body["task_id"])
        content = (task.get("report") or {}).get("content", {})
        metrics = {item["key"]: item for item in content.get("metrics", [])}
        evidence = content.get("evidence", [])
        checks["completed"] = task["status"] == "completed"
        checks["progress_reported"] = bool(task.get("_stages"))
        checks["execution_status"] = content.get("execution_status") in {"completed", "partial"}
        checks["evidence_indexed"] = bool(evidence) and all(item.get("evidence_id") for item in evidence)
        checks["metric_scope"] = all(
            {"period", "filters", "evidence_id", "unit"} <= set(item)
            for item in metrics.values()
        )
        checks["advice_separate"] = isinstance(content.get("recommendations"), list)
        checks["metric_issues_listed"] = isinstance(content.get("metric_issues"), list)
        facts = content.get("facts", [])
        checks["facts_carry_evidence"] = bool(facts) and all("证据" in fact or "【" in fact for fact in facts)

        # Cancel path: a second task is cancelled right after submission.
        second = client.post(
            f"/api/v1/sessions/{sid}/messages",
            json={"content": "最近半年各渠道销售趋势，并给出退款金额率与产品排行"},
            headers={"Prefer": "respond-async"},
        ).json()
        cancel = client.post(f"/api/v1/tasks/{second['task_id']}/cancel")
        checks["cancel_ok"] = cancel.status_code == 200
        time.sleep(2)
        after = poll(client, second["task_id"], timeout=120)
        checks["cancel_marks_terminal"] = after["status"] in {"failed", "completed"}

        receipt.update(
            session_id=sid,
            first_task_id=body["task_id"],
            submit_seconds=submit_seconds,
            stages=task.get("_stages"),
            mode=content.get("provenance", {}).get("mode"),
            execution_status=content.get("execution_status"),
            metrics={key: {"value": value.get("value"), "period": value.get("period"), "unit": value.get("unit"),
                           "evidence_id": value.get("evidence_id"), "filters": value.get("filters")}
                     for key, value in metrics.items()},
            evidence_count=len(evidence),
            recommendations=content.get("recommendations", [])[:5],
            metric_issues=content.get("metric_issues", []),
            facts=content.get("facts", [])[:3],
            cancel_task_id=second["task_id"],
            cancel_status=after["status"],
            cancel_error=after.get("error_code"),
        )
    receipt["checks"] = checks
    receipt["status"] = "PASS" if all(checks.values()) else "FAIL"
    receipt["finished_utc"] = dt.datetime.now(dt.UTC).isoformat()
    stamp = started.strftime("%Y%m%dT%H%M%S%fZ")
    path = ROOT / "demo/logs" / f"async-{stamp}.json"
    path.write_text(json.dumps(receipt, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"status": receipt["status"], "evidence": str(path),
                      "failed": [name for name, ok in checks.items() if not ok]}, ensure_ascii=False))
    return 0 if receipt["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
