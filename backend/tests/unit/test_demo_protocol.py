import json

import pytest
from a2a.helpers import new_text_part
from a2a.types import Artifact, Task

from datainsight.agents.business import plan, summarize
from datainsight.integrations.a2a.server import local_url
from datainsight.integrations.mcp.server import validate_readonly_sql
from datainsight.orchestration.pipeline import _artifact_payload


@pytest.mark.parametrize("question", ["分析退款率", "refund rate by category"])
def test_refund_rate_is_not_silently_answered_with_amount(question):
    with pytest.raises(ValueError, match="退款率"):
        plan(question)


@pytest.mark.parametrize("question", ["品类销售", "每日趋势", "最近30天销售趋势", "退款"])
def test_rule_plans_pass_sql_boundary(question):
    kind, sql = plan(question)
    assert kind in {"sales", "trend", "refund"}
    assert "LIMIT 200" in validate_readonly_sql(sql)


@pytest.mark.parametrize(
    "sql",
    [
        "DELETE FROM orders",
        "SELECT * FROM users",
        "SELECT * FROM information_schema.tables",
        "SELECT SLEEP(30) FROM orders",
        "SELECT LOAD_FILE('/etc/passwd') FROM orders",
        "SELECT * FROM orders; DELETE FROM orders",
        "SELECT * FROM orders FOR UPDATE",
        "SELECT * INTO OUTFILE '/tmp/data' FROM orders",
        "SELECT @@version FROM orders",
        "WITH t AS (SELECT * FROM orders) SELECT * FROM t",
        "SELECT * FROM orders UNION SELECT * FROM refunds",
    ],
)
def test_unsafe_queries_rejected(sql):
    with pytest.raises(ValueError):
        validate_readonly_sql(sql)


def test_client_limit_cannot_expand_server_boundary():
    sql = validate_readonly_sql("SELECT category FROM orders LIMIT 999999 OFFSET 8000")
    assert "LIMIT 200" in sql
    assert "OFFSET" not in sql


@pytest.mark.parametrize(
    "url", ["http://example.com", "https://127.0.0.1", "http://user:secret@localhost"]
)
def test_untrusted_agent_endpoints_rejected(url):
    with pytest.raises(ValueError):
        local_url(url)


def test_analysis_empty_rows_is_explicit():
    result = summarize("销售", "sales", {"columns": ["category", "sales"], "rows": []}, "test")
    assert result["provenance"]["model_used"] is False
    assert result["charts"][0]["x"] == []
    assert "没有数据" in result["findings"][1]


def test_real_sdk_artifact_extraction():
    from a2a.types import StreamResponse

    content = {"columns": ["category", "sales"], "rows": [["图书", 120.0]]}
    task = Task(
        id="remote-task",
        artifacts=[Artifact(artifact_id="result", parts=[new_text_part(json.dumps(content))])],
    )
    assert _artifact_payload((task, None)) == content
    assert _artifact_payload(StreamResponse(task=task)) == content
