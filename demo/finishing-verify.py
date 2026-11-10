"""Verify session list metadata and the audit trail endpoint end to end."""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
QUESTION = "最近半年各品类销售表现如何？"


def main() -> int:
    state = json.loads((ROOT / "demo/.runtime.json").read_text(encoding="utf-8"))
    started = dt.datetime.now(dt.UTC)
    receipt: dict[str, object] = {"started_utc": started.isoformat(), "mock": False, "status": "BLOCKED"}
    checks: dict[str, bool] = {}
    with httpx.Client(base_url="http://127.0.0.1:18000", timeout=320, trust_env=False) as client:
        login = client.post(
            "/api/v1/auth/login",
            json={"username": state["admin_username"], "password": state["admin_password"]},
        )
        assert login.status_code == 200, "login failed"
        client.headers["Authorization"] = "Bearer " + login.json()["access_token"]

        sid = client.post("/api/v1/sessions", json={}).json()["id"]
        task = client.post(f"/api/v1/sessions/{sid}/messages", json={"content": QUESTION}).json()
        assert task["status"] == "completed", "analysis must complete for this check"

        sessions = client.get("/api/v1/sessions", params={"page_size": 5}).json()["items"]
        target = next(item for item in sessions if item["id"] == sid)
        checks["session_listed_first"] = sessions[0]["id"] == sid
        checks["session_report_count"] = target.get("report_count") == 1
        checks["session_has_last_active"] = bool(target.get("last_active_at"))
        checks["title_is_compact"] = len(target["title"]) <= 29

        audit = client.get("/api/v1/audit-logs", params={"page_size": 10})
        body = audit.json() if audit.status_code == 200 else {}
        actions = [item["action"] for item in body.get("items", [])]
        checks["audit_ok"] = audit.status_code == 200
        checks["audit_submit"] = "analysis.submit" in actions
        checks["audit_complete"] = "analysis.complete" in actions
        newest = body.get("items", [{}])[0]
        checks["audit_metadata_mode"] = bool(
            str(newest.get("metadata", {}).get("mode", "")).startswith("MULTI_AGENT")
        )
        receipt.update(
            session_id=sid,
            task_id=task["task_id"],
            session_title=target["title"],
            report_count=target.get("report_count"),
            last_active_at=target.get("last_active_at"),
            audit_status=audit.status_code,
            audit_actions=actions[:6],
            newest_audit_metadata=newest.get("metadata"),
        )
    receipt["checks"] = checks
    receipt["status"] = "PASS" if all(checks.values()) else "FAIL"
    receipt["finished_utc"] = dt.datetime.now(dt.UTC).isoformat()
    stamp = started.strftime("%Y%m%dT%H%M%S%fZ")
    path = ROOT / "demo/logs" / f"finishing-{stamp}.json"
    path.write_text(json.dumps(receipt, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"status": receipt["status"], "evidence": str(path), "failed": [k for k, v in checks.items() if not v]}, ensure_ascii=False))
    return 0 if receipt["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
