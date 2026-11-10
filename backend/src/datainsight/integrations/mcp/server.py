"""Official MCP server for bounded, read-only business queries."""

from __future__ import annotations

import asyncio
import datetime
import decimal
import json
import logging
import os
import time
from typing import Any

from mcp.server import MCPServer

server = MCPServer("DataInsight Business Data", version="0.2.0")
_TABLES = frozenset({"orders", "refunds", "products", "order_items"})
_MAX_ROWS = 200
_audit = logging.getLogger("datainsight.mcp.audit")
_FUNCTIONS = frozenset(
    {
        "sum",
        "count",
        "avg",
        "min",
        "max",
        "coalesce",
        "ifnull",
        "abs",
        "round",
        "date",
        "year",
        "month",
        "date_format",
        "time_to_str",
        "ts_or_ds_to_date",
    }
)


def validate_readonly_sql(sql: str) -> str:
    import sqlglot
    from sqlglot import exp

    if not sql or len(sql) > 10_000:
        raise ValueError("SQL size is invalid")
    try:
        statements = sqlglot.parse(sql, read="mysql")
    except sqlglot.errors.ParseError:
        raise ValueError("SQL cannot be parsed") from None
    if len(statements) != 1 or not isinstance(statements[0], exp.Select):
        raise ValueError("Only a single SELECT is allowed")
    tree = statements[0]
    if tree.args.get("into") or tree.args.get("locks") or tree.args.get("with_"):
        raise ValueError("Unsupported SELECT clause")
    for node in tree.walk():
        if isinstance(
            node,
            (exp.Subquery, exp.Union, exp.Command, exp.Var, exp.Parameter, exp.SessionParameter),
        ):
            raise ValueError("Unsupported SQL expression")
        if isinstance(node, exp.Table):
            if node.name not in _TABLES or node.db or node.catalog:
                raise ValueError("Table is not allowed")
        if isinstance(node, exp.Func) and not isinstance(node, exp.Binary):
            name = node.name.lower() if isinstance(node, exp.Anonymous) else node.sql_name().lower()
            if name not in _FUNCTIONS:
                raise ValueError("Function is not allowed")
        if isinstance(node, (exp.Subquery, exp.Union, exp.Command, exp.Var, exp.Parameter)):
            raise ValueError("Unsupported SQL expression")
    if not any(tree.find_all(exp.Table)):
        raise ValueError("A business table is required")
    # Always replace client LIMIT/OFFSET so neither can enlarge server bounds.
    tree.set("limit", exp.Limit(expression=exp.Literal.number(_MAX_ROWS)))
    tree.set("offset", None)
    return tree.sql(dialect="mysql")


def _json_value(value: Any) -> Any:
    if isinstance(value, decimal.Decimal):
        return float(value)
    if isinstance(value, (datetime.datetime, datetime.date)):
        return value.isoformat()
    return value


@server.tool()
async def execute_readonly_sql(sql: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
    """Execute a single read-only SELECT against the configured business database.

    Tables: orders, order_items, products, refunds. Joins are allowed; subqueries,
    CTEs, unions and variables are not. Results are capped at 200 rows.
    """
    try:
        statement = validate_readonly_sql(sql)
    except ValueError:
        # Safe validation feedback allows model correction; never echo rejected SQL or errors.
        return {"error_code": "QUERY_REJECTED", "retryable": True}
    return await asyncio.to_thread(_execute, statement, params)


@server.tool()
async def describe_business_schema() -> dict[str, Any]:
    """List the business tables, columns and metric definitions available to queries."""
    return await asyncio.to_thread(_describe)


def _connection() -> Any:
    import pymysql

    return pymysql.connect(
        host=os.environ.get("BUSINESS_MYSQL_HOST", "127.0.0.1"),
        port=int(os.environ.get("BUSINESS_MYSQL_PORT", "13307")),
        user=os.environ.get("BUSINESS_MYSQL_USER", "datainsight_readonly"),
        password=os.environ.get("BUSINESS_MYSQL_PASSWORD", ""),
        database=os.environ.get("BUSINESS_MYSQL_DATABASE", "datainsight_business"),
        connect_timeout=3,
        read_timeout=5,
        write_timeout=5,
        cursorclass=pymysql.cursors.DictCursor,
    )


def _describe() -> dict[str, Any]:
    connection = _connection()
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT TABLE_NAME, COLUMN_NAME, DATA_TYPE FROM information_schema.COLUMNS "
                "WHERE TABLE_SCHEMA = DATABASE() ORDER BY TABLE_NAME, ORDINAL_POSITION"
            )
            rows = cursor.fetchall()
        tables: dict[str, list[dict[str, str]]] = {}
        for row in rows:
            name = str(row["TABLE_NAME"])
            if name not in _TABLES:
                continue
            tables.setdefault(name, []).append(
                {"name": str(row["COLUMN_NAME"]), "type": str(row["DATA_TYPE"])}
            )
        return {
            "tables": [{"name": name, "columns": columns} for name, columns in tables.items()],
            "row_limit": _MAX_ROWS,
            "definitions": {
                "paid_sales_amount": (
                    "SUM(orders.total_amount) WHERE status IN ('paid','completed')"
                ),
                "refund_amount": "SUM(refunds.amount) WHERE status = 'approved'",
                "refund_amount_rate": "refund_amount / paid_sales_amount (amount only)",
            },
        }
    finally:
        connection.close()


def _execute(statement: str, params: dict[str, Any] | None) -> dict[str, Any]:
    import pymysql

    connection = _connection()
    started = time.monotonic()
    try:
        with connection.cursor() as cursor:
            cursor.execute("SET SESSION MAX_EXECUTION_TIME=3000")
            cursor.execute("SET SESSION TRANSACTION READ ONLY")
            # Empty parameters must not trigger PyMySQL interpolation of DATE_FORMAT % tokens.
            if params:
                cursor.execute(statement, params)
            else:
                cursor.execute(statement)
            rows = cursor.fetchmany(200)
            columns = [str(c[0]) for c in cursor.description or ()]
        data = [[_json_value(value) for value in row.values()] for row in rows]
        if len(json.dumps(data)) > 256_000:
            raise ValueError("Query output exceeds maximum size")
        _audit.info(
            "business_query rows=%s elapsed_ms=%s",
            len(rows),
            int((time.monotonic() - started) * 1000),
        )
        return {
            "columns": columns,
            "rows": data,
            "row_count": len(rows),
            "truncated": len(rows) == 200,
        }
    except pymysql.MySQLError:
        raise ValueError("Business database query failed") from None
    finally:
        connection.close()


async def run_server(host: str = "127.0.0.1", port: int = 8765) -> None:
    await server.run_streamable_http_async(host=host, port=port, streamable_http_path="/mcp")
