"""Real multi-turn verification: a follow-up question reuses the previous report.

Creates one session, asks a product question, then a bare follow-up, and checks
that the second report declares used_history and routes to the refund Agent.
"""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
FIRST = "最近半年产品销售排行前三名是哪些？"
FOLLOWUP = "那退款呢"


def main() -> int:
    state = json.loads((ROOT / "demo/.runtime.json").read_text(encoding="utf-8"))
    started = dt.datetime.now(dt.UTC)
    receipt: dict[str, object] = {
        "started_utc": started.isoformat(),
        "mock": False,
        "first_question": FIRST,
        "followup_question": FOLLOWUP,
        "status": "BLOCKED",
    }
    checks: dict[str, bool] = {}
    with httpx.Client(base_url="http://127.0.0.1:18000", timeout=300, trust_env=False) as client:
        login = client.post(
            "/api/v1/auth/login",
            json={"username": state["admin_username"], "password": state["admin_password"]},
        )
        assert login.status_code == 200, "login failed"
        client.headers["Authorization"] = "Bearer " + login.json()["access_token"]
        session = client.post("/api/v1/sessions", json={})
        assert session.status_code == 201, "session create failed"
        sid = session.json()["id"]

        first = client.post(f"/api/v1/sessions/{sid}/messages", json={"content": FIRST})
        assert first.status_code == 200, "first analysis failed"
        first_task = first.json()
        first_report = (first_task.get("report") or {}).get("content", {})
        first_prov = first_report.get("provenance", {})
        second = client.post(f"/api/v1/sessions/{sid}/messages", json={"content": FOLLOWUP})
        assert second.status_code == 200, "follow-up request failed"
        second_task = second.json()
        second_report = (second_task.get("report") or {}).get("content", {})
        second_prov = second_report.get("provenance", {})
        history = client.get(f"/api/v1/sessions/{sid}/messages").json()

        checks["first_completed"] = first_task["status"] == "completed"
        checks["second_completed"] = second_task["status"] == "completed"
        checks["first_without_history"] = first_prov.get("followup", {}).get("used_history") is False
        checks["second_uses_history"] = second_prov.get("followup", {}).get("used_history") is True
        second_agents = [item.get("key") for item in second_report.get("agents", [])]
        checks["followup_routed_to_refund"] = "refund" in second_agents
        checks["second_has_data"] = bool(second_report.get("datasets")) and bool(second_report.get("metrics"))
        checks["history_four_messages"] = len(history["items"]) == 4
        receipt.update(
            session_id=sid,
            first_task_id=first_task["task_id"],
            second_task_id=second_task["task_id"],
            first_mode=first_prov.get("mode"),
            first_agents=[item.get("key") for item in first_report.get("agents", [])],
            second_mode=second_prov.get("mode"),
            second_agents=second_agents,
            second_followup=second_prov.get("followup"),
            second_summary=second_report.get("summary"),
            second_metrics=second_report.get("metrics"),
            history_messages=len(history["items"]),
        )
    receipt["checks"] = checks
    receipt["status"] = "PASS" if all(checks.values()) else "FAIL"
    receipt["finished_utc"] = dt.datetime.now(dt.UTC).isoformat()
    stamp = started.strftime("%Y%m%dT%H%M%S%fZ")
    path = ROOT / "demo/logs" / f"followup-{stamp}.json"
    path.write_text(json.dumps(receipt, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"status": receipt["status"], "evidence": str(path), "failed": [k for k, v in checks.items() if not v]}, ensure_ascii=False))
    return 0 if receipt["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
