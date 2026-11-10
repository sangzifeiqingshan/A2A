"""Bounded direct diagnostic of real A2A executor path; safe categories only."""
import asyncio
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "demo"))
import run
state = run.credentials()
os.environ.update(run.env_for(state))
os.chdir(ROOT / "backend")
from mcp import Client
from datainsight.agents.intelligent import run_analysis
from datainsight.integrations.mcp.server import validate_readonly_sql
import sqlglot
from sqlglot import exp


class ObservedClient:
    def __init__(self, client):
        self.client = client

    async def list_tools(self):
        return await self.client.list_tools()

    async def call_tool(self, name, arguments):
        statement = arguments.get("sql", "")
        try:
            validate_readonly_sql(statement)
            boundary = "accepted"
        except ValueError as exc:
            allowed = {"Function is not allowed", "Unsupported SQL expression", "Table is not allowed", "Unsupported SELECT clause"}
            boundary = str(exc) if str(exc) in allowed else "rejected"
        tree = sqlglot.parse_one(statement, read="mysql")
        functions = [n.sql_name() for n in tree.walk() if isinstance(n, exp.Func)]
        print(json.dumps({"tool": name, "boundary": boundary, "function_types": functions}), flush=True)
        return await self.client.call_tool(name, arguments)


async def main():
    try:
        async with Client("http://127.0.0.1:8765/mcp") as client:
            output = await run_analysis(ObservedClient(client), "分析最近六个月的销售趋势，找出表现最好的产品，并分析退款情况。", "diagnostic-real")
        print(json.dumps({"status": "completed", "provenance": output["provenance"],
                          "datasets": len(output.get("datasets", []))}, ensure_ascii=False))
    except Exception as exc:
        def categories(error):
            if isinstance(error, BaseExceptionGroup):
                return [item for child in error.exceptions for item in categories(child)]
            safe = str(error) if str(error).isupper() and len(str(error)) < 80 else "DETAILS_SUPPRESSED"
            return [{"category": type(error).__name__, "code": safe}]
        print(json.dumps({"status": "failed", "errors": categories(exc)}))


if __name__ == "__main__":
    asyncio.run(main())
