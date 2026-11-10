"""Deterministic metric arithmetic over query results.

Models may describe numbers but must never compute them: every metric here is
derived from rows actually returned by the MCP query layer, and carries its own
period, filter note, unit and evidence reference so two numbers can be compared
before a ratio is derived.
"""

from __future__ import annotations

from typing import Any

PAID_SALES_ALIASES = ("paid_sales", "sales", "total_sales", "paid_amount")
ORDER_ALIASES = ("order_count", "orders", "paid_orders")
REFUND_ALIASES = ("refund_amount", "refunds", "refund_total")
PRODUCT_ALIASES = ("product_name", "name", "sku")
PERIOD_COLUMNS = ("period_start", "period_end")
DATE_COLUMNS = ("day", "month", "ordered_at", "refunded_at")


def _normalise(value: str) -> str:
    return value.strip().lower().replace(" ", "_")


def _column_index(columns: list[str], aliases: tuple[str, ...]) -> int | None:
    normalised = [_normalise(column) for column in columns]
    for alias in aliases:
        if alias in normalised:
            return normalised.index(alias)
    return None


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    return None


def dataset_period(dataset: dict[str, Any]) -> str:
    """The period a dataset actually covers, derived from its own rows."""
    columns = [_normalise(str(column)) for column in dataset.get("columns", [])]
    rows = dataset.get("rows") or []
    if "period_start" in columns and "period_end" in columns and len(rows) == 1:
        start = rows[0][columns.index("period_start")]
        end = rows[0][columns.index("period_end")]
        if start and end:
            return f"{str(start)[:10]}..{str(end)[:10]}"
    for name in DATE_COLUMNS:
        if name not in columns:
            continue
        index = columns.index(name)
        values = sorted(str(row[index])[:10] for row in rows if row[index])
        if values:
            return f"{values[0]}..{values[-1]}"
    return ""


def _find(
    datasets: list[dict[str, Any]], aliases: tuple[str, ...]
) -> tuple[float, dict[str, Any]] | None:
    for dataset in datasets:
        index = _column_index(dataset.get("columns", []), aliases)
        if index is None:
            continue
        rows = dataset.get("rows", [])
        if len(rows) != 1:
            continue
        value = _number(rows[0][index])
        if value is not None:
            return value, dataset
    return None


def single_value(datasets: list[dict[str, Any]], aliases: tuple[str, ...]) -> float | None:
    """Read a single aggregate row such as SUM(total_amount) AS paid_sales."""
    found = _find(datasets, aliases)
    return found[0] if found else None


def labelled_rows(
    datasets: list[dict[str, Any]], label_aliases: tuple[str, ...], value_aliases: tuple[str, ...]
) -> list[tuple[str, float]]:
    """Read a label/value table such as product ranking, keeping query order."""
    for dataset in datasets:
        columns = dataset.get("columns", [])
        label_index = _column_index(columns, label_aliases)
        if label_index is None:
            label_index = 0
        value_index = _column_index(columns, value_aliases)
        if value_index is None:
            continue
        if label_index == value_index:
            continue
        rows = dataset.get("rows", [])
        if len(rows) < 2:
            continue
        values: list[tuple[str, float]] = []
        for row in rows:
            value = _number(row[value_index])
            if value is None:
                values = []
                break
            values.append((str(row[label_index]), value))
        if values:
            return values
    return []


def share_of_total(top: float, total: float) -> float | None:
    if total <= 0:
        return None
    return round(top / total * 100, 2)


def growth(current: float, previous: float) -> float | None:
    if previous <= 0:
        return None
    return round((current - previous) / previous * 100, 2)


def _metric(
    key: str,
    label: str,
    value: float,
    unit: str,
    definition: str,
    dataset: dict[str, Any] | None = None,
    filters: str = "",
) -> dict[str, Any]:
    return {
        "key": key,
        "label": label,
        "value": round(value, 2),
        "unit": unit,
        "definition": definition,
        "period": dataset_period(dataset) if dataset else "",
        "filters": filters,
        "evidence_id": str((dataset or {}).get("evidence_id", "")),
    }


def agent_metrics(profile: str, datasets: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Metrics an individual agent can prove from its own query results."""
    metrics: list[dict[str, Any]] = []
    if not datasets:
        return metrics
    sales_filter = "订单状态 paid/completed"
    refund_filter = "退款状态 approved"
    if profile in {"sales", "orchestrator"}:
        sales = _find(datasets, PAID_SALES_ALIASES)
        orders = _find(datasets, ORDER_ALIASES)
        if sales:
            metrics.append(
                _metric(
                    "paid_sales",
                    "销售总额",
                    sales[0],
                    "CNY",
                    "SUM(orders.total_amount)，状态为 paid/completed",
                    sales[1],
                    sales_filter,
                )
            )
        if orders:
            metrics.append(
                _metric(
                    "order_count",
                    "有效订单数",
                    orders[0],
                    "笔",
                    "状态为 paid/completed 的订单数",
                    orders[1],
                    sales_filter,
                )
            )
        if sales and orders and orders[0]:
            metrics.append(
                _metric(
                    "average_order_value",
                    "客单价",
                    sales[0] / orders[0],
                    "CNY",
                    "销售总额 / 有效订单数",
                    sales[1],
                    sales_filter,
                )
            )
    if profile == "refund":
        refund = _find(datasets, REFUND_ALIASES)
        if refund:
            metrics.append(
                _metric(
                    "refund_amount",
                    "退款金额",
                    refund[0],
                    "CNY",
                    "SUM(refunds.amount)，状态为 approved",
                    refund[1],
                    refund_filter,
                )
            )
    if profile == "product":
        ranking = labelled_rows(datasets, PRODUCT_ALIASES, PAID_SALES_ALIASES)
        ranking_total = sum(value for _, value in ranking)
        total = _find(datasets, PAID_SALES_ALIASES)
        if ranking:
            top_name, top_value = ranking[0]
            metrics.append(
                _metric(
                    "top_product_sales",
                    f"首位产品销售额（{top_name}）",
                    top_value,
                    "CNY",
                    "按销售额降序的第一行",
                    datasets[0],
                )
            )
            in_list = share_of_total(top_value, ranking_total)
            if in_list is not None:
                metrics.append(
                    _metric(
                        "top_product_share",
                        "首位产品占榜单比例",
                        in_list,
                        "%",
                        "首位产品销售额 / 榜单内产品销售额合计（不是全量销售占比）",
                        datasets[0],
                    )
                )
            if total and total[0] > 0:
                overall = share_of_total(top_value, total[0])
                if overall is not None:
                    metrics.append(
                        _metric(
                            "top_product_share_of_total",
                            "首位产品占全量销售比例",
                            overall,
                            "%",
                            "首位产品销售额 / 同期全量销售总额",
                            total[1],
                        )
                    )
    return metrics


def combine(
    agent_metrics_list: list[list[dict[str, Any]]]
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Merge agent metrics; derive cross-agent ratios only when their scopes match."""
    merged: list[dict[str, Any]] = []
    seen: set[str] = set()
    for metrics in agent_metrics_list:
        for item in metrics:
            if item["key"] in seen:
                continue
            seen.add(item["key"])
            merged.append(item)

    issues: list[dict[str, Any]] = []
    values = {item["key"]: item for item in merged}
    refund = values.get("refund_amount")
    paid = values.get("paid_sales")
    if refund is not None and paid is not None:
        refund_period = str(refund.get("period", ""))
        paid_period = str(paid.get("period", ""))
        if not refund_period or not paid_period:
            issues.append(
                {
                    "code": "PERIOD_UNKNOWN",
                    "message": "退款金额或销售总额缺少可核实的时间范围，未计算退款金额率。",
                    "metrics": ["refund_amount", "paid_sales"],
                }
            )
        elif refund_period != paid_period:
            issues.append(
                {
                    "code": "PERIOD_MISMATCH",
                    "message": (
                        f"退款金额覆盖 {refund_period}，销售总额覆盖 {paid_period}，"
                        "口径不一致，未计算退款金额率。"
                    ),
                    "metrics": ["refund_amount", "paid_sales"],
                }
            )
        elif refund.get("unit") != paid.get("unit"):
            issues.append(
                {
                    "code": "UNIT_MISMATCH",
                    "message": "退款金额与销售总额币种不一致，未计算退款金额率。",
                    "metrics": ["refund_amount", "paid_sales"],
                }
            )
        elif paid["value"]:
            merged.append(
                _metric(
                    "refund_amount_rate",
                    "退款金额率",
                    refund["value"] / paid["value"] * 100,
                    "%",
                    "退款金额 / 销售总额（金额口径，不等同于退款订单率）",
                    None,
                    f"分子 {refund.get('evidence_id')}；分母 {paid.get('evidence_id')}",
                )
            )
    return merged, issues
