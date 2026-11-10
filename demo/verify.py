"""Real local HTTP integration verification; never prints login credentials or tokens."""
import json
import sys
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
state = json.loads((ROOT / "demo" / ".runtime.json").read_text(encoding="utf-8"))
with httpx.Client(base_url="http://127.0.0.1:18000", timeout=100, trust_env=False) as client:
    assert client.get("/api/v1/sessions").status_code == 401
    response = client.post("/api/v1/auth/login", json={"username": state["admin_username"], "password": state["admin_password"]})
    assert response.status_code == 200, "Real login failed"
    client.headers["Authorization"] = "Bearer " + response.json()["access_token"]
    session = client.post("/api/v1/sessions", json={})
    assert session.status_code == 201, "Session creation failed"
    session_id = session.json()["id"]
    results = []
    for question in ["各品类销售额是多少？", "最近30天销售趋势", "各品类退款情况"]:
        response = client.post(f"/api/v1/sessions/{session_id}/messages", json={"content": question})
        assert response.status_code == 200, "Analysis API failed"
        data = response.json()
        if data["status"] != "completed":
            print(json.dumps({"question": question, "status": data["status"], "error_code": data.get("error_code")}, ensure_ascii=False))
            sys.exit(1)
        report = data["report"]
        assert report and report["content"]["rows"], "Missing durable result"
        assert client.get(f"/api/v1/tasks/{data['task_id']}").json()["status"] == "completed"
        assert client.get(f"/api/v1/reports/{report['id']}").status_code == 200
        results.append({"question": question, "task_id": data["task_id"], "report_id": report["id"], "rows": len(report["content"]["rows"]), "provenance": report["content"].get("provenance")})
    history = client.get(f"/api/v1/sessions/{session_id}/messages").json()
    assert len(history["items"]) == 6, "Conversation did not persist"
    result = {"status": "PASS", "real_login": True, "session_id": session_id, "history_messages": len(history["items"]), "results": results}
    (ROOT / "demo" / "logs" / "integration-result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False))
