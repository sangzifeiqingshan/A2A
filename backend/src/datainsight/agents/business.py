"""Transparent bounded demo planner and deterministic analysis (not an LLM)."""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta
from typing import Any


def plan(question: str) -> tuple[str, str]:
    if not question.strip() or len(question) > 2_000:
        raise ValueError("Question must contain between 1 and 2000 characters")
    if re.search(r"删除|修改|更新|清空|drop\s|delete\s|update\s", question, re.I):
        raise ValueError("Only read-only business analysis is supported")
    if re.search(r"退款率|退款比例|refund\s+rate", question, re.I):
        raise ValueError("当前演示仅支持退款金额，不支持退款率；请明确询问退款金额。")
    if not any(
        word in question.lower()
        for word in (
            "销售",
            "品类",
            "类别",
            "商品",
            "订单",
            "退款",
            "趋势",
            "每日",
            "按天",
            "收入",
            "营收",
            "sales",
            "refund",
            "trend",
            "daily",
            "order",
        )
    ):
        raise ValueError("演示规则计划仅支持销售、品类、订单、退款与每日趋势问题。")
    range_match = re.search(r"(?:最近|过去|近)\s*(\d{1,3})\s*天", question)
    date_filter = ""
    refund_date_filter = ""
    if range_match:
        days = int(range_match[1])
        if not 1 <= days <= 365:
            raise ValueError("Date range must be between 1 and 365 days")
        start = (datetime.now(UTC) - timedelta(days=days)).strftime("%Y-%m-%d %H:%M:%S")
        date_filter = f" AND ordered_at >= '{start}'"
        refund_date_filter = f" AND r.refunded_at >= '{start}'"
    if "退款" in question or "refund" in question.lower():
        return (
            "refund",
            "SELECT o.category, SUM(r.amount) AS refund_amount FROM refunds r "
            "JOIN orders o ON r.order_id = o.id WHERE r.status = 'approved'"
            + refund_date_filter
            + " GROUP BY o.category ORDER BY refund_amount DESC",
        )
    if any(word in question.lower() for word in ("趋势", "每日", "按天", "trend", "daily")):
        return (
            "trend",
            "SELECT DATE(ordered_at) AS day, SUM(total_amount) AS sales, COUNT(*) AS orders "
            "FROM orders WHERE status IN ('paid', 'completed')"
            + date_filter
            + " GROUP BY DATE(ordered_at) ORDER BY day",
        )
    return (
        "sales",
        "SELECT category, SUM(total_amount) AS sales, COUNT(*) AS orders "
        "FROM orders WHERE status IN ('paid', 'completed')"
        + date_filter
        + " GROUP BY category ORDER BY sales DESC",
    )


def summarize(
    question: str, kind: str, dataset: dict[str, Any], correlation_id: str
) -> dict[str, Any]:
    rows = dataset["rows"]
    labels = [str(row[0]) for row in rows]
    values = [float(row[1]) for row in rows]
    total = sum(values)
    metric = "退款金额" if kind == "refund" else "销售额"
    title = "每日销售趋势" if kind == "trend" else "各品类" + metric
    findings = [f"本次查询返回 {len(rows)} 个分组，{metric}合计 {total:,.2f}。"]
    if rows:
        largest = max(range(len(values)), key=values.__getitem__)
        findings.append(f"最高分组为 {labels[largest]}，{metric} {values[largest]:,.2f}。")
    else:
        findings.append("当前筛选下没有数据；不据空结果推断业务异常。")
    return {
        "summary": f"{title}：{metric}合计 {total:,.2f}。",
        "columns": dataset["columns"],
        "rows": rows,
        "charts": [
            {
                "type": "line" if kind == "trend" else "bar",
                "title": title,
                "x": labels,
                "series": [{"name": metric, "data": values}],
            }
        ],
        "findings": findings,
        "provenance": {
            "planner": "rule-based-demo-v1",
            "data_source": "synthetic_demo_mysql",
            "protocols": ["A2A official SDK", "MCP official SDK"],
            "correlation_id": correlation_id,
            "row_count": len(rows),
            "truncated": dataset.get("truncated", False),
            "scope": (
                "synthetic demo data; explicit 最近/过去/近N天 is applied in UTC; "
                "otherwise all available data"
            ),
            "model_used": False,
        },
        "steps": [
            {"agent": "Planner", "status": "completed", "method": "rule-based"},
            {"agent": "SQL", "status": "completed", "tool": "execute_readonly_sql"},
            {"agent": "Analysis", "status": "completed"},
            {"agent": "Report", "status": "completed"},
        ],
    }
