"""Multi-Agent contracts: routing, deterministic metrics, merge and mode reporting."""

import json

import pytest

from datainsight.agents import metrics as metric_rules
from datainsight.agents.profiles import fallback_sql, get_profile, route_keywords
from datainsight.integrations.mcp.server import validate_readonly_sql
from datainsight.orchestration.pipeline import (
    _base_compose,
    _deterministic_summary,
    _mode,
)
from datainsight.orchestration.planner import AgentTask, Plan, rule_plan


def agent(key, name, url):
    from datainsight.orchestration.registry import DiscoveredAgent

    return DiscoveredAgent(key=key, url=url, name=name, description="d", skills=[], card=None)


def test_product_join_query_is_allowed_and_bounded():
    sql = (
        "SELECT p.name AS product_name, SUM(oi.amount) AS paid_sales FROM order_items oi "
        "JOIN products p ON p.id = oi.product_id JOIN orders o ON o.id = oi.order_id "
        "GROUP BY p.name ORDER BY paid_sales DESC LIMIT 5"
    )
    validated = validate_readonly_sql(sql)
    assert "LIMIT 200" in validated
    assert "products" in validated and "order_items" in validated


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT * FROM customers",
        "SELECT * FROM products; DROP TABLE orders",
        "SELECT SUM(amount) FROM refunds WHERE status = 'approved' AND 1 = (SELECT 1 FROM orders)",
        "SELECT IF(status='paid', 1, 0) FROM orders",
    ],
)
def test_new_tables_do_not_weaken_the_query_boundary(sql):
    with pytest.raises(ValueError):
        validate_readonly_sql(sql)


@pytest.mark.parametrize(
    ("question", "expected"),
    [
        ("各产品销售额排行", ["product"]),
        ("最近半年退款金额和退款金额率", ["refund", "sales"]),
        ("最近半年整体经营情况", ["sales"]),
    ],
)
def test_rule_routing_selects_specialists(question, expected):
    keys = route_keywords(question)
    for key in expected:
        assert key in keys


def test_rule_planner_never_selects_an_undiscovered_agent():
    available = [agent("sales", "Sales", "http://127.0.0.1:8766")]
    plan = rule_plan("产品排行和退款情况", available)
    assert plan.mode == "RULE_PLANNER"
    assert [task.agent for task in plan.tasks] == ["sales"]


def test_fallback_sql_stays_inside_the_safe_boundary():
    for profile in ("sales", "product", "refund"):
        assert "LIMIT 200" in validate_readonly_sql(fallback_sql(profile, "最近30天销售"))


def _with_period(columns, rows, period=("2026-05-08T00:00:00", "2026-11-05T23:59:59")):
    dataset = {"columns": columns, "rows": rows, "evidence_id": "ev-1"}
    if period is not None:
        dataset["columns"] = ["period_start", "period_end", *columns]
        dataset["rows"] = [[period[0], period[1], *row] for row in rows]
    return dataset


def test_refund_rate_uses_amount_denominator_and_is_traceable():
    sales = metric_rules.agent_metrics(
        "sales", [_with_period(["paid_sales", "order_count"], [[200000.0, 400]])]
    )
    refund = metric_rules.agent_metrics(
        "refund", [_with_period(["refund_amount"], [[10000.0]])]
    )
    merged, issues = metric_rules.combine([sales, refund])
    rate = next(item for item in merged if item["key"] == "refund_amount_rate")
    assert rate["value"] == 5.0
    assert rate["unit"] == "%"
    assert "退款金额 / 销售总额" in rate["definition"]
    assert "不等同于退款订单率" in rate["definition"]
    assert issues == []
    paid = next(item for item in merged if item["key"] == "paid_sales")
    assert paid["period"] == "2026-05-08..2026-11-05"
    assert paid["evidence_id"] == "ev-1"
    assert paid["filters"] == "订单状态 paid/completed"


def test_rate_is_blocked_when_periods_do_not_match():
    sales = metric_rules.agent_metrics(
        "sales",
        [
            _with_period(
                ["paid_sales"], [[200000.0]], ("2026-05-08T00:00:00", "2026-11-05T00:00:00")
            )
        ],
    )
    refund = metric_rules.agent_metrics(
        "refund",
        [
            _with_period(
                ["refund_amount"], [[10000.0]], ("2026-06-01T00:00:00", "2026-06-30T00:00:00")
            )
        ],
    )
    merged, issues = metric_rules.combine([sales, refund])
    assert not any(item["key"] == "refund_amount_rate" for item in merged)
    assert issues and issues[0]["code"] == "PERIOD_MISMATCH"
    assert "口径不一致" in issues[0]["message"]


def test_rate_is_blocked_when_period_is_unknown():
    sales = metric_rules.agent_metrics(
        "sales", [{"columns": ["paid_sales"], "rows": [[200000.0]], "evidence_id": "e1"}]
    )
    refund = metric_rules.agent_metrics(
        "refund", [{"columns": ["refund_amount"], "rows": [[10000.0]], "evidence_id": "e2"}]
    )
    merged, issues = metric_rules.combine([sales, refund])
    assert not any(item["key"] == "refund_amount_rate" for item in merged)
    assert issues[0]["code"] == "PERIOD_UNKNOWN"


def test_metrics_are_absent_rather_than_invented():
    assert metric_rules.agent_metrics("refund", [{"columns": ["category"], "rows": [["A"]]}]) == []
    only_refund = [
        {"key": "refund_amount", "label": "退款", "value": 1, "unit": "CNY", "definition": "d"}
    ]
    merged, issues = metric_rules.combine([only_refund])
    assert merged == only_refund
    assert issues == []


def test_product_concentration_is_computed_from_returned_rows():
    datasets = [
        {
            "columns": ["product_name", "paid_sales"],
            "rows": [["甲", 60.0], ["乙", 30.0], ["丙", 10.0]],
        }
    ]
    metrics = metric_rules.agent_metrics("product", datasets)
    share = next(item for item in metrics if item["key"] == "top_product_share")
    assert share["value"] == 60.0


def completed(agent_key, summary, datasets, metrics, mode="LLM_MODE", rows=1):
    return {
        "agent": agent_key,
        "name": agent_key,
        "url": "http://127.0.0.1:8766",
        "status": "completed",
        "task": "task",
        "reason": "reason",
        "elapsed_ms": 12,
        "result": {
            "summary": summary,
            "datasets": datasets,
            "charts": [],
            "facts": [f"{agent_key} fact"],
            "hypotheses": [f"{agent_key} hypothesis"],
            "limitations": ["agent limit"],
            "metrics": metrics,
            "data_range": "2026-05-01..2026-11-01",
            "provenance": {
                "mode": mode,
                "tools": [{"name": "execute_readonly_sql"}],
                "model_calls": 2,
            },
        },
    }


def test_compose_merges_agents_and_reports_failures_honestly():
    dispatched = [
        completed(
            "sales",
            "销售合计 200000",
            [{"columns": ["paid_sales"], "rows": [[200000.0]]}],
            [
                {
                    "key": "paid_sales",
                    "label": "销售总额",
                    "value": 200000.0,
                    "unit": "CNY",
                    "definition": "d",
                }
            ],
        ),
        {
            "agent": "refund",
            "name": "Refund",
            "status": "failed",
            "error_code": "AGENT_TIMEOUT",
            "task": "q",
        },
    ]
    composed = _base_compose("q", dispatched)
    assert len(composed["datasets"]) == 1
    assert composed["datasets"][0]["title"].startswith("销售分析 Agent")
    assert composed["agent_traces"][1]["status"] == "failed"
    assert any("退款分析 Agent（AGENT_TIMEOUT）" in item for item in composed["limitations"])


def test_mode_is_llm_only_when_every_agent_and_synthesis_used_the_model():
    plan = Plan(tasks=[AgentTask("sales", "q", "r")], mode="LLM_PLANNER", detail="d")
    llm = [completed("sales", "s", [], [])]
    assert _mode(plan, llm, True)[0] == "MULTI_AGENT_LLM_MODE"
    assert _mode(plan, llm, False)[0] == "MULTI_AGENT_MIXED_MODE"
    fallback = [completed("sales", "s", [], [], mode="RULE_FALLBACK_MODE")]
    assert _mode(plan, fallback, False)[0] == "MULTI_AGENT_RULE_MODE"


def test_deterministic_summary_uses_agent_statements_only():
    dispatched = [completed("sales", "销售合计 200000", [], [])]
    summary = _deterministic_summary("销售如何", dispatched, [])
    assert "销售合计 200000" in summary
    assert "2 个 Agent" not in summary


def test_agent_profiles_expose_distinct_skills():
    skills = {get_profile(key).skill_id for key in ("sales", "product", "refund")}
    assert skills == {"sales-analysis", "product-analysis", "refund-analysis"}


def test_schema_payload_is_json_serialisable():
    assert json.loads(json.dumps({"tables": ["orders"]}))["tables"] == ["orders"]


@pytest.mark.asyncio
async def test_transient_model_error_is_retried_once(monkeypatch):
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    from datainsight.agents import intelligent
    from datainsight.integrations.llm.client import ModelUnavailable

    monkeypatch.setattr(intelligent.asyncio, "sleep", AsyncMock())
    gateway = SimpleNamespace(
        complete=AsyncMock(
            side_effect=[ModelUnavailable("MODEL_TIMEOUT"), {"content": "ok"}]
        )
    )
    assert await intelligent._complete(gateway, [], []) == {"content": "ok"}
    assert gateway.complete.await_count == 2

    permanent = SimpleNamespace(
        complete=AsyncMock(side_effect=ModelUnavailable("MODEL_UNAVAILABLE"))
    )
    with pytest.raises(ModelUnavailable):
        await intelligent._complete(permanent, [], [])
    assert permanent.complete.await_count == 1


def test_agent_rank_prefers_model_results():
    from datainsight.orchestration import pipeline

    assert pipeline._rank(completed("sales", "s", [], [])) == 3
    assert pipeline._rank(completed("sales", "s", [], [], mode="RULE_FALLBACK_MODE")) == 2
    assert pipeline._rank({"agent": "sales", "status": "failed"}) == 1
    assert pipeline._needs_retry({"agent": "sales", "status": "failed"}) is True
    assert pipeline._needs_retry(completed("sales", "s", [], [])) is False


@pytest.mark.asyncio
async def test_degraded_agent_is_retried_once_and_replaced(monkeypatch):
    import time

    from datainsight.orchestration import pipeline

    degraded = completed("sales", "规则汇总", [], [], mode="RULE_FALLBACK_MODE")
    better = completed("sales", "模型汇总", [], [])
    seen: list[list[str]] = []

    async def fake_dispatch(_agents, tasks, _correlation_id, timeout=110.0):
        seen.append([task.agent for task in tasks])
        assert timeout > 0
        return [better]

    monkeypatch.setattr(pipeline, "dispatch_all", fake_dispatch)
    merged, retried, details = await pipeline._retry_degraded_agents(
        [], [degraded], "cid", time.monotonic() + 200
    )
    assert retried == ["sales"]
    assert seen == [["sales"]]
    assert merged[0]["result"]["summary"] == "模型汇总"
    assert merged[0]["attempts"] == 2
    assert details[0]["improved"] is True


@pytest.mark.asyncio
async def test_retry_is_skipped_when_budget_is_short(monkeypatch):
    import time

    from datainsight.orchestration import pipeline

    called = False

    async def fake_dispatch(*_args, **_kwargs):
        nonlocal called
        called = True
        return []

    monkeypatch.setattr(pipeline, "dispatch_all", fake_dispatch)
    degraded = completed("sales", "s", [], [], mode="RULE_FALLBACK_MODE")
    merged, retried, details = await pipeline._retry_degraded_agents(
        [], [degraded], "cid", time.monotonic() + 5
    )
    assert merged == [degraded] and retried == [] and details == [] and called is False


@pytest.mark.asyncio
async def test_worse_retry_never_replaces_a_good_result(monkeypatch):
    import time

    from datainsight.orchestration import pipeline

    good = completed("sales", "模型汇总", [], [])

    async def fake_dispatch(*_args, **_kwargs):
        return [completed("sales", "规则汇总", [], [], mode="RULE_FALLBACK_MODE")]

    monkeypatch.setattr(pipeline, "dispatch_all", fake_dispatch)
    merged, retried, details = await pipeline._retry_degraded_agents(
        [], [good], "cid", time.monotonic() + 200
    )
    # A model-quality result is never retried, so nothing can downgrade it.
    assert merged == [good] and retried == [] and details == []


def test_one_verbose_agent_cannot_crowd_out_other_agents():
    three = [{"columns": ["c"], "rows": [["x"]]} for _ in range(3)]
    dispatched = [
        completed("sales", "s", three, []),
        completed("product", "p", three, []),
        completed("refund", "r", three, []),
    ]
    composed = _base_compose("q", dispatched)
    titles = [item["title"] for item in composed["datasets"]]
    assert len(titles) == 6
    for title in ("销售分析 Agent", "产品分析 Agent", "退款分析 Agent"):
        assert sum(1 for name in titles if name.startswith(title)) == 2


def test_duplicate_statement_from_two_agents_is_reported_once():
    first = completed("sales", "s", [], [])
    first["result"]["facts"] = ["销售总额 2,090,921.69 元"]
    second = completed("product", "p", [], [])
    second["result"]["facts"] = ["销售总额  2,090,921.69 元", "首位产品 212,069.05 元"]
    dispatched = [first, second]
    composed = _base_compose("q", dispatched)
    assert len([item for item in composed["facts"] if "2,090,921.69" in item]) == 1
    assert any("首位产品" in item for item in composed["facts"])
    assert composed["facts"][0].startswith("【销售分析 Agent】")


def test_history_block_is_explicit_and_bounded():
    from datainsight.orchestration.planner import history_block

    assert history_block(None) == ""
    recap = history_block(
        [
            {
                "question": "最近半年产品销售排行",
                "summary": "首位产品 212,069.05 元",
                "metrics": [{"label": "销售总额", "value": 2090921.69, "unit": "CNY"}],
            }
        ]
    )
    assert "最近半年产品销售排行" in recap
    assert "首位产品 212,069.05 元" in recap
    assert "销售总额 2,090,921.69CNY" in recap


def test_bare_follow_up_is_made_self_contained():
    from datainsight.orchestration.planner import _followup_question

    history = [{"question": "最近半年产品销售排行", "summary": "s"}]
    enriched = _followup_question("那退款呢", history)
    assert enriched == "承接上文「最近半年产品销售排行」；追问：那退款呢"
    long_question = "分析最近半年各品类销售趋势并给出退款金额率"
    assert _followup_question(long_question, history) == long_question
    assert _followup_question("那退款呢", None) == "那退款呢"


def test_follow_up_routing_uses_previous_turn():
    available = [
        agent("sales", "Sales", "u1"),
        agent("product", "Product", "u2"),
        agent("refund", "Refund", "u3"),
    ]
    # Without history only the words in the current turn decide the route.
    assert [task.agent for task in rule_plan("那退款呢", available).tasks] == ["refund"]
    history = [{"question": "最近半年产品销售排行", "summary": "s"}]
    routed = rule_plan("那退款呢", available, history)
    assert "refund" in [task.agent for task in routed.tasks]
    assert routed.tasks[0].question.startswith("承接上文")


def test_history_context_is_chronological_and_bounded():
    from types import SimpleNamespace

    from datainsight.services.analysis_workflow import history_context

    older = SimpleNamespace(
        content={
            "question": "旧问题",
            "summary": "旧结论",
            "metrics": [{"label": "销售总额", "value": 10.0, "unit": "CNY"}, {"label": "坏值"}],
            "data_range": "2026-05-01..2026-11-01",
        }
    )
    newer = SimpleNamespace(content={"question": "新问题", "summary": "新结论", "metrics": []})
    items = history_context([newer, older])  # repository returns newest first
    assert [item["question"] for item in items] == ["旧问题", "新问题"]
    assert items[0]["metrics"] == [{"label": "销售总额", "value": 10.0, "unit": "CNY"}]
    assert history_context([]) == []


def test_history_block_includes_reusable_table_shape():
    from datainsight.orchestration.planner import history_block

    recap = history_block(
        [
            {
                "question": "产品销售排行",
                "summary": "首位 212,069.05",
                "metrics": [],
                "datasets": [
                    {
                        "title": "产品分析 Agent · 查询 1",
                        "columns": ["product_name", "paid_sales"],
                        "row_count": 20,
                        "preview": [["甲", 212069.05], ["乙", 130000.0]],
                    }
                ],
            }
        ]
    )
    assert "表格：产品分析 Agent · 查询 1" in recap
    assert "列：product_name、paid_sales" in recap
    assert "共 20 行" in recap
    assert "甲 212069.05" in recap


def test_dataset_digest_keeps_shape_and_drops_heavy_values():
    from datainsight.services.analysis_workflow import dataset_digest

    digest = dataset_digest(
        {
            "datasets": [
                {"title": "T1", "columns": ["a", "b"], "rows": [["x" * 60, 1.23456], ["y", 2]]},
                {"title": "T2", "columns": ["c"], "rows": [["z"]]},
                {"title": "T3", "columns": ["d"], "rows": [["w"]]},
            ]
        }
    )
    assert len(digest) == 2
    assert digest[0]["columns"] == ["a", "b"]
    assert digest[0]["row_count"] == 2
    assert len(str(digest[0]["preview"][0][0])) == 24
    assert digest[0]["preview"][0][1] == 1.23


def test_model_gateway_accepts_a_planner_model_override():
    from datainsight.core.config import Settings
    from datainsight.integrations.llm.client import ModelGateway

    settings = Settings(
        _env_file=None, OPENAI_API_KEY="test-only-key", OPENAI_MODEL="main-model"
    )
    gateway = ModelGateway(settings=settings, model="fast-model")
    assert gateway.model == "fast-model"
    default = ModelGateway(settings=settings)
    assert default.model == "main-model"


@pytest.mark.asyncio
async def test_planner_uses_the_configured_fast_model(monkeypatch):
    from datainsight.core.config import Settings
    from datainsight.orchestration import planner

    captured: dict[str, object] = {}

    class FakeGateway:
        def __init__(self, model=None, settings=None):
            captured["model"] = model
            self.model = model or "main-model"
            self.settings = Settings(
                _env_file=None, OPENAI_API_KEY="k", OPENAI_MODEL="main-model"
            )

        async def complete(self, messages, tools):
            captured["system"] = messages[0]["content"]
            return {
                "content": '{"tasks": [{"agent": "sales", "question": "q", "reason": "r"}]}'
            }

        async def close(self):
            return None

    monkeypatch.setattr(planner, "ModelGateway", FakeGateway)
    monkeypatch.setattr(
        planner,
        "get_settings",
        lambda: Settings(
            _env_file=None,
            OPENAI_API_KEY="k",
            OPENAI_MODEL="main-model",
            PLANNER_MODEL="fast-model",
        ),
    )
    agents = [agent("sales", "Sales", "http://127.0.0.1:8766")]
    plan = await planner.plan_tasks("销售如何", agents)
    assert captured["model"] == "fast-model"
    assert plan.model == "fast-model"
    assert plan.mode == "LLM_PLANNER"


@pytest.mark.asyncio
async def test_planner_without_override_keeps_the_main_model(monkeypatch):
    from datainsight.core.config import Settings
    from datainsight.orchestration import planner

    captured: dict[str, object] = {}

    class FakeGateway:
        def __init__(self, model=None, settings=None):
            captured["model"] = model
            self.model = model or "main-model"
            self.settings = Settings(
                _env_file=None, OPENAI_API_KEY="k", OPENAI_MODEL="main-model"
            )

        async def complete(self, messages, tools):
            return {"content": '{"tasks": [{"agent": "sales", "question": "q", "reason": "r"}]}'}

        async def close(self):
            return None

    monkeypatch.setattr(planner, "ModelGateway", FakeGateway)
    monkeypatch.setattr(
        planner,
        "get_settings",
        lambda: Settings(_env_file=None, OPENAI_API_KEY="k", OPENAI_MODEL="main-model"),
    )
    plan = await planner.plan_tasks("销售如何", [agent("sales", "Sales", "u")])
    assert captured["model"] is None
    assert plan.model == "main-model"


def test_data_range_comes_from_query_results_not_prose():
    from datainsight.orchestration.pipeline import _period_from_datasets

    period = _period_from_datasets(
        [
            {
                "columns": ["period_start", "period_end"],
                "rows": [["2026-05-08T08:16:17", "2026-11-05T22:51:12"]],
            }
        ]
    )
    assert period == "2026-05-08 至 2026-11-05"

    daily = _period_from_datasets(
        [{"columns": ["day", "paid_sales"], "rows": [["2026-07-02", 1], ["2026-06-01", 2]]}]
    )
    assert daily == "2026-06-01 至 2026-07-02"

    assert _period_from_datasets([{"columns": ["paid_sales"], "rows": [[1]]}]) == ""


@pytest.mark.asyncio
async def test_dispatch_returns_partial_results_instead_of_waiting(monkeypatch):
    import asyncio

    from datainsight.orchestration import dispatch as dispatch_module
    from datainsight.orchestration.planner import AgentTask

    async def fake_dispatch(agent, task, _correlation_id, _timeout=110.0):
        if agent.key == "slow":
            await asyncio.sleep(5)
        return {
            "agent": agent.key,
            "name": agent.name,
            "status": "completed",
            "result": {"summary": "ok"},
            "elapsed_ms": 1,
            "task": task.question,
        }

    monkeypatch.setattr(dispatch_module, "dispatch", fake_dispatch)
    agents = [agent("fast", "Fast", "u1"), agent("slow", "Slow", "u2")]
    tasks = [AgentTask("fast", "q", "r"), AgentTask("slow", "q", "r")]
    started = __import__("time").monotonic()
    results = await dispatch_module.dispatch_all(agents, tasks, "cid", timeout=0.2)
    assert __import__("time").monotonic() - started < 2
    assert {item["agent"]: item["status"] for item in results} == {
        "fast": "completed",
        "slow": "failed",
    }
    slow = next(item for item in results if item["agent"] == "slow")
    assert slow["error_code"] == "AGENT_TIMEOUT"


def test_session_title_is_compact_and_stable():
    from datainsight.repositories.workflow import session_title

    assert session_title("销售额如何？") == "销售额如何？"
    assert session_title("  帮我  分析最近半年销售  ") == "分析最近半年销售"
    long = "分析最近半年各品类与产品的销售表现并指出最值得加推的产品与改进建议"
    title = session_title(long)
    assert title.endswith("…")
    assert len(title) == 29
    assert session_title("   ") == "新会话"
    assert session_title("请") == "请"


def test_advice_is_never_classified_as_a_fact():
    from datainsight.orchestration.pipeline import classify_statement

    assert classify_statement("销售总额为 2,105,254.26 元") == "fact"
    assert classify_statement("建议优先加推星耀 Pro 14") == "recommendation"
    assert classify_statement("应考虑扩大食品饮料的渠道投入") == "recommendation"
    assert classify_statement("2026 年 10 月销售额环比下降 5.73%") == "fact"


def test_execution_status_is_independent_from_model_mode():
    from datainsight.orchestration.pipeline import execution_status

    ok = [completed("sales", "s", [], [])]
    partial = [completed("sales", "s", [], []), {"agent": "refund", "status": "failed"}]
    failed = [{"agent": "sales", "status": "failed"}]
    assert execution_status(ok) == "completed"
    assert execution_status(partial) == "partial"
    assert execution_status(failed) == "failed"
    # A rule-mode Agent still counts as executed.
    rule_mode = [completed("sales", "s", [], [], mode="RULE_FALLBACK_MODE")]
    assert execution_status(rule_mode) == "completed"


def test_facts_carry_evidence_ids_and_advice_is_separate():
    first = completed("sales", "s", [], [])
    first["result"]["datasets"] = [
        {"columns": ["paid_sales"], "rows": [[1]], "evidence_id": "sales-1"}
    ]
    first["result"]["facts"] = ["销售总额 200000 元"]
    first["result"]["recommendations"] = ["建议优先加推甲产品"]
    composed = _base_compose("q", [first])
    assert composed["facts"][0].startswith("【销售分析 Agent｜证据 sales-1】")
    assert composed["recommendations"] == ["【销售分析 Agent】建议优先加推甲产品"]
    assert composed["evidence"][0]["evidence_id"] == "sales-1"


def test_product_ranking_reports_both_share_definitions():
    datasets = [
        {
            "columns": ["product_name", "paid_sales"],
            "rows": [["甲", 60.0], ["乙", 40.0]],
            "evidence_id": "p-1",
        },
        {
            "columns": ["period_start", "period_end", "paid_sales"],
            "rows": [["2026-05-08T00:00:00", "2026-11-05T00:00:00", 300.0]],
            "evidence_id": "p-2",
        },
    ]
    metrics = {item["key"]: item for item in metric_rules.agent_metrics("product", datasets)}
    assert metrics["top_product_share"]["value"] == 60.0
    assert "不是全量销售占比" in metrics["top_product_share"]["definition"]
    assert metrics["top_product_share_of_total"]["value"] == 20.0
    assert "全量销售总额" in metrics["top_product_share_of_total"]["definition"]


@pytest.mark.asyncio
async def test_background_task_can_be_cancelled_and_registry_cleans_up(monkeypatch):
    import asyncio

    from datainsight.services import task_runner

    started = asyncio.Event()

    async def fake_execute(*_args, **_kwargs):
        started.set()
        await asyncio.sleep(30)

    class _Session:
        async def __aenter__(self):
            return object()

        async def __aexit__(self, *_exc):
            return False

    monkeypatch.setattr(task_runner, "execute_analysis", fake_execute)
    await task_runner.start(
        lambda: _Session(),
        task_id="task-1",
        step_id="step-1",
        session_id="s",
        user_id=1,
        question="q",
        correlation_id="c",
    )
    await asyncio.wait_for(started.wait(), timeout=2)
    assert task_runner.running_ids() == ["task-1"]
    assert task_runner.cancel("task-1") is True
    for _ in range(50):
        if not task_runner.running_ids():
            break
        await asyncio.sleep(0.02)
    assert task_runner.running_ids() == []
    assert task_runner.cancel("task-1") is False
    assert task_runner.cancel("unknown") is False
