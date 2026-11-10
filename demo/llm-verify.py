"""Real HTTP model/fallback receipt; no mock and no credential output."""
import argparse
import datetime as dt
import json
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--question", default="分析最近六个月的销售趋势，找出表现最好的产品，并分析退款情况。")
    parser.add_argument("--expect", choices=["LLM_MODE", "RULE_FALLBACK_MODE"], default="LLM_MODE")
    parser.add_argument("--restore", help="Existing session ID: read history only")
    args = parser.parse_args()
    state = json.loads((ROOT / "demo/.runtime.json").read_text(encoding="utf-8"))
    started = dt.datetime.now(dt.UTC)
    receipt = {"started_utc": started.isoformat(), "expected_mode": args.expect,
               "mock": False, "question": args.question, "status": "BLOCKED"}
    with httpx.Client(base_url="http://127.0.0.1:18000", timeout=130, trust_env=False) as client:
        login = client.post("/api/v1/auth/login", json={"username": state["admin_username"], "password": state["admin_password"]})
        assert login.status_code == 200, "login failed"
        client.headers["Authorization"] = "Bearer " + login.json()["access_token"]
        if args.restore:
            history = client.get(f"/api/v1/sessions/{args.restore}/messages")
            history.raise_for_status()
            tasks = [item["content"]["task_id"] for item in history.json()["items"] if item["role"] == "assistant"]
            assert tasks, "no saved report"
            reports = [client.get(f"/api/v1/tasks/{task}").json()["report"] for task in tasks]
            assert all(report for report in reports), "report lost"
            receipt.update(status="PASS", session_id=args.restore, restored_reports=len(reports),
                           history_messages=len(history.json()["items"]), after_restart=True)
        else:
            session = client.post("/api/v1/sessions", json={})
            assert session.status_code == 201
            sid = session.json()["id"]
            response = client.post(f"/api/v1/sessions/{sid}/messages", json={"content": args.question})
            receipt.update(session_id=sid, http_status=response.status_code)
            assert response.status_code == 200
            task = response.json()
            receipt.update(task_id=task["task_id"], task_status=task["status"], error_code=task.get("error_code"))
            if task.get("report"):
                report = task["report"]
                content = report["content"]
                provenance = content["provenance"]
                receipt.update(report_id=report["id"], provenance=provenance,
                               datasets=[{"columns": x["columns"], "rows": len(x["rows"])} for x in content.get("datasets", [])],
                               charts=len(content["charts"]), limitations=content.get("limitations", []),
                               findings=content["findings"], summary=content["summary"])
                history = client.get(f"/api/v1/sessions/{sid}/messages").json()
                receipt["history_messages"] = len(history["items"])
                if provenance.get("mode") == args.expect and len(history["items"]) == 2:
                    if args.expect != "LLM_MODE" or (provenance.get("model_used") is True and len(provenance.get("tools", [])) >= 2):
                        receipt["status"] = "PASS"
    receipt["finished_utc"] = dt.datetime.now(dt.UTC).isoformat()
    stamp = started.strftime("%Y%m%dT%H%M%S%fZ")
    output = ROOT / "demo/logs" / f"llm-verification-{stamp}.json"
    output.write_text(json.dumps(receipt, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"status": receipt["status"], "evidence": str(output),
                      "task_status": receipt.get("task_status"),
                      "mode": receipt.get("provenance", {}).get("mode"),
                      "session_id": receipt.get("session_id")}, ensure_ascii=False))
    return 0 if receipt["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
