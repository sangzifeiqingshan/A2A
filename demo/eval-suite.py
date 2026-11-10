"""Fixed evaluation suite for the multi-Agent analysis system.

Each case is deterministic and asserts against real HTTP responses and the real
business database; nothing is judged by another model. Run:

    backend/.venv/Scripts/python.exe -B demo/eval-suite.py
    backend/.venv/Scripts/python.exe -B demo/eval-suite.py --only routing,metrics
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import time
from pathlib import Path

import httpx
import pymysql

ROOT = Path(__file__).resolve().parents[1]


class Suite:
    def __init__(self, client: httpx.Client, state: dict) -> None:
        self.client = client
        self.state = state
        self.results: list[dict[str, object]] = []

    # -- helpers ---------------------------------------------------------
    def new_session(self) -> str:
        return self.client.post("/api/v1/sessions", json={}).json()["id"]

    def ask(self, session_id: str, question: str, *, wait: bool = True) -> dict:
        response = self.client.post(
            f"/api/v1/sessions/{session_id}/messages",
            json={"content": question},
            headers={"Prefer": "respond-async"},
        )
        task = response.json()
        if not wait or task["status"] != "running":
            return task
        deadline = time.monotonic() + 330
        while time.monotonic() < deadline:
            task = self.client.get(f"/api/v1/tasks/{task['task_id']}").json()
            if task["status"] != "running":
                return task
            time.sleep(1.5)
        raise TimeoutError("task did not finish")

    def business_scalar(self, sql: str) -> float:
        connection = pymysql.connect(
            host="127.0.0.1",
            port=self.state["mysql_port"],
            user="commerce_reader",
            password=self.state["business_password"],
            database="datainsight_demo_business",
            charset="utf8mb4",
        )
        try:
            with connection.cursor() as cursor:
                cursor.execute(sql)
                row = cursor.fetchone()
                return float(row[0] or 0)
        finally:
            connection.close()

    def record(self, name: str, passed: bool, detail: dict) -> None:
        self.results.append({"case": name, "passed": passed, "detail": detail})

    # -- cases -----------------------------------------------------------
    def case_routing(self) -> None:
        sid = self.new_session()
        task = self.ask(sid, "最近半年产品销售排行前三名是哪些？")
        content = (task.get("report") or {}).get("content", {})
        agents = [item.get("key") for item in content.get("agents", [])]
        mode = content.get("provenance", {}).get("mode")
        self.record(
            "routing",
            "product" in agents and str(mode).startswith("MULTI_AGENT"),
            {"agents": agents, "mode": mode},
        )

    def case_metrics(self) -> None:
        sid = self.new_session()
        task = self.ask(sid, "最近半年各品类销售表现如何？")
        content = (task.get("report") or {}).get("content", {})
        metrics = {item["key"]: item for item in content.get("metrics", [])}
        paid = metrics.get("paid_sales")
        total = self.business_scalar(
            "SELECT SUM(total_amount) FROM orders WHERE status IN ('paid','completed') "
            "AND ordered_at >= '2026-05-08'"
        )
        reported = float(paid["value"]) if paid else None
        passed = reported is not None and abs(reported - total) < 1.0
        self.record(
            "metrics",
            passed,
            {"reported": reported, "database": round(total, 2), "period": (paid or {}).get("period")},
        )

    def case_refund_scope(self) -> None:
        sid = self.new_session()
        task = self.ask(sid, "最近半年退款金额和退款金额率是多少？")
        content = (task.get("report") or {}).get("content", {})
        metrics = {item["key"]: item for item in content.get("metrics", [])}
        issues = content.get("metric_issues") or []
        rate = metrics.get("refund_amount_rate")
        paid = metrics.get("paid_sales")
        if rate is None:
            passed = any(issue.get("code") in {"PERIOD_UNKNOWN", "PERIOD_MISMATCH"} for issue in issues)
            detail = {"rate": None, "issues": [issue.get("code") for issue in issues]}
        else:
            passed = bool(paid) and rate.get("period") == paid.get("period")
            detail = {"rate": rate.get("value"), "rate_period": rate.get("period"), "paid_period": (paid or {}).get("period")}
        self.record("refund_scope", passed, detail)

    def case_followup(self) -> None:
        sid = self.new_session()
        self.ask(sid, "最近半年产品销售排行前三名是哪些？")
        second = self.ask(sid, "那退款呢")
        content = (second.get("report") or {}).get("content", {})
        followup = content.get("provenance", {}).get("followup", {})
        agents = [item.get("key") for item in content.get("agents", [])]
        self.record(
            "followup",
            followup.get("used_history") is True and "refund" in agents,
            {"followup": followup, "agents": agents},
        )

    def case_evidence(self) -> None:
        sid = self.new_session()
        task = self.ask(sid, "最近半年各品类与产品的销售表现如何？")
        content = (task.get("report") or {}).get("content", {})
        evidence_ids = {item.get("evidence_id") for item in content.get("evidence", [])}
        facts = content.get("facts") or []
        tagged = [fact for fact in facts if any(str(eid) in fact for eid in evidence_ids if eid)]
        passed = bool(evidence_ids) and len(tagged) == len(facts) and bool(facts)
        self.record(
            "evidence",
            passed,
            {"evidence": len(evidence_ids), "facts": len(facts), "tagged": len(tagged)},
        )

    def case_cancel(self) -> None:
        sid = self.new_session()
        task = self.ask(sid, "最近半年各渠道销售趋势与产品排行，并说明退款金额率", wait=False)
        cancel = self.client.post(f"/api/v1/tasks/{task['task_id']}/cancel")
        time.sleep(2)
        state = self.client.get(f"/api/v1/tasks/{task['task_id']}").json()
        passed = (
            cancel.status_code == 200
            and state["status"] in {"failed", "completed"}
        )
        self.record(
            "cancel",
            passed,
            {"cancel_status": cancel.status_code, "task_status": state["status"], "error": state.get("error_code")},
        )


CASES = {
    "routing": "case_routing",
    "metrics": "case_metrics",
    "refund_scope": "case_refund_scope",
    "followup": "case_followup",
    "evidence": "case_evidence",
    "cancel": "case_cancel",
}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--only", default="", help="Comma separated case names")
    args = parser.parse_args()
    selected = [name.strip() for name in args.only.split(",") if name.strip()] or list(CASES)
    unknown = [name for name in selected if name not in CASES]
    if unknown:
        print(json.dumps({"status": "ERROR", "unknown_cases": unknown}))
        return 2

    state = json.loads((ROOT / "demo/.runtime.json").read_text(encoding="utf-8"))
    started = dt.datetime.now(dt.UTC)
    with httpx.Client(base_url="http://127.0.0.1:18000", timeout=340, trust_env=False) as client:
        login = client.post(
            "/api/v1/auth/login",
            json={"username": state["admin_username"], "password": state["admin_password"]},
        )
        assert login.status_code == 200, "login failed"
        client.headers["Authorization"] = "Bearer " + login.json()["access_token"]
        suite = Suite(client, state)
        for name in selected:
            try:
                getattr(suite, CASES[name])()
            except Exception as exc:
                suite.record(name, False, {"exception": type(exc).__name__})

    passed = sum(1 for item in suite.results if item["passed"])
    receipt = {
        "started_utc": started.isoformat(),
        "finished_utc": dt.datetime.now(dt.UTC).isoformat(),
        "cases": suite.results,
        "passed": passed,
        "total": len(suite.results),
        "status": "PASS" if passed == len(suite.results) and suite.results else "FAIL",
    }
    stamp = started.strftime("%Y%m%dT%H%M%S%fZ")
    path = ROOT / "demo/logs" / f"eval-{stamp}.json"
    path.write_text(json.dumps(receipt, ensure_ascii=False, indent=2), encoding="utf-8")
    print(
        json.dumps(
            {
                "status": receipt["status"],
                "passed": f"{passed}/{len(suite.results)}",
                "failed": [item["case"] for item in suite.results if not item["passed"]],
                "evidence": str(path),
            },
            ensure_ascii=False,
        )
    )
    return 0 if receipt["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
