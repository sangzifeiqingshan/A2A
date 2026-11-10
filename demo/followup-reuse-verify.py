"""Verify that a follow-up can reuse the table shape of the previous answer.

Q1 asks for a product ranking; Q2 asks to break "that table" down by channel.
A passing run shows the second report reuses the earlier table and comes back
with a channel dimension, without re-asking the user for context.
"""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
FIRST = "最近半年产品销售排行前三名是哪些？"
FOLLOWUP = "把刚才那个表按渠道拆开"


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
    with httpx.Client(base_url="http://127.0.0.1:18000", timeout=320, trust_env=False) as client:
        login = client.post(
            "/api/v1/auth/login",
            json={"username": state["admin_username"], "password": state["admin_password"]},
        )
        assert login.status_code == 200, "login failed"
        client.headers["Authorization"] = "Bearer " + login.json()["access_token"]
        sid = client.post("/api/v1/sessions", json={}).json()["id"]

        first = client.post(f"/api/v1/sessions/{sid}/messages", json={"content": FIRST})
        assert first.status_code == 200, "first analysis failed"
        second = client.post(f"/api/v1/sessions/{sid}/messages", json={"content": FOLLOWUP})
        assert second.status_code == 200, "follow-up request failed"
        first_task, second_task = first.json(), second.json()
        first_content = (first_task.get("report") or {}).get("content", {})
        second_content = (second_task.get("report") or {}).get("content", {})
        prov = second_content.get("provenance", {})

        datasets = [item for item in second_content.get("datasets", []) if isinstance(item, dict)]
        columns = {str(column).lower() for item in datasets for column in item.get("columns", [])}
        summary = str(second_content.get("summary", ""))

        checks["first_completed"] = first_task["status"] == "completed"
        checks["second_completed"] = second_task["status"] == "completed"
        checks["used_history"] = prov.get("followup", {}).get("used_history") is True
        checks["channel_dimension"] = "channel" in columns
        checks["mentions_channel"] = "渠道" in summary
        checks["names_top_channel"] = any(
            name in summary for name in ("天猫", "官网", "抖音", "线下")
        )
        checks["reused_metric"] = any(
            "paid_sales" in {str(column).lower() for column in item.get("columns", [])}
            for item in datasets
        )
        receipt.update(
            session_id=sid,
            first_mode=first_content.get("provenance", {}).get("mode"),
            second_mode=prov.get("mode"),
            second_agents=[item.get("key") for item in second_content.get("agents", [])],
            second_followup=prov.get("followup"),
            second_summary=summary[:600],
            second_columns=sorted(columns),
            second_metrics=second_content.get("metrics"),
        )
    receipt["checks"] = checks
    receipt["status"] = "PASS" if all(checks.values()) else "FAIL"
    receipt["finished_utc"] = dt.datetime.now(dt.UTC).isoformat()
    stamp = started.strftime("%Y%m%dT%H%M%S%fZ")
    path = ROOT / "demo/logs" / f"followup-reuse-{stamp}.json"
    path.write_text(json.dumps(receipt, ensure_ascii=False, indent=2), encoding="utf-8")
    print(
        json.dumps(
            {
                "status": receipt["status"],
                "evidence": str(path),
                "failed": [name for name, ok in checks.items() if not ok],
                "columns": receipt["second_columns"],
            },
            ensure_ascii=False,
        )
    )
    return 0 if receipt["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
