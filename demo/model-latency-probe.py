"""Measure real model latency (sequential or concurrent); no credentials printed.

Run: backend/.venv/Scripts/python.exe -B demo/model-latency-probe.py --runs 8 --concurrency 3
"""

from __future__ import annotations

import argparse
import concurrent.futures
import datetime as dt
import json
import os
import statistics
import time
from pathlib import Path
from typing import Any

import httpx

ROOT = Path(__file__).resolve().parents[1]
PROMPT = (
    "You are the orchestrator of a multi-Agent business analysis team. "
    "Return ONLY JSON: {\"tasks\": [{\"agent\": \"sales\", \"question\": \"...\", "
    "\"reason\": \"...\"}]}. Available agents: sales, product, refund."
)


def _call(base: str, model: str, key: str, index: int, timeout: float) -> dict[str, Any]:
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": PROMPT},
            {"role": "user", "content": f"分析最近半年产品销售表现与退款情况（探测 #{index}）"},
        ],
        "max_completion_tokens": 300,
    }
    started = time.monotonic()
    try:
        with httpx.Client(timeout=timeout, trust_env=False) as client:
            response = client.post(
                base.rstrip("/") + "/chat/completions",
                headers={"Authorization": f"Bearer {key}"},
                json=payload,
            )
        elapsed = round(time.monotonic() - started, 2)
        content = ""
        if response.status_code == 200:
            body = response.json()
            if body.get("choices"):
                content = body["choices"][0]["message"].get("content") or ""
        return {
            "run": index,
            "seconds": elapsed,
            "status": "ok" if content else "empty",
            "chars": len(content),
        }
    except httpx.TimeoutException:
        return {"run": index, "seconds": round(time.monotonic() - started, 2), "status": "timeout"}
    except Exception:
        return {"run": index, "seconds": round(time.monotonic() - started, 2), "status": "error"}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--runs", type=int, default=6)
    parser.add_argument("--concurrency", type=int, default=1)
    parser.add_argument("--timeout", type=float, default=90.0)
    args = parser.parse_args()
    state = json.loads((ROOT / "demo/.runtime.json").read_text(encoding="utf-8"))
    base = os.environ.get("OPENAI_BASE_URL") or state.get("model_base_url")
    model = os.environ.get("OPENAI_MODEL") or state.get("model")
    key = os.environ.get("OPENAI_API_KEY", "")
    if not (base and model and key):
        print(json.dumps({"status": "BLOCKED", "reason": "model not configured in this shell"}))
        return 1

    wall_started = time.monotonic()
    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, args.concurrency)) as pool:
        samples = list(
            pool.map(lambda i: _call(base, model, key, i + 1, args.timeout), range(args.runs))
        )
    wall = round(time.monotonic() - wall_started, 2)
    durations = sorted(float(sample["seconds"]) for sample in samples)
    summary = {
        "runs": len(samples),
        "concurrency": args.concurrency,
        "timeouts": sum(1 for sample in samples if sample["status"] == "timeout"),
        "failures": sum(1 for sample in samples if sample["status"] != "ok"),
        "p50_seconds": round(statistics.median(durations), 2),
        "max_seconds": durations[-1],
        "wall_seconds": wall,
        "over_30s": sum(1 for value in durations if value > 30),
    }
    receipt = {
        "started_utc": dt.datetime.now(dt.UTC).isoformat(),
        "model": model,
        "samples": samples,
        "summary": summary,
        "mock": False,
    }
    stamp = dt.datetime.now(dt.UTC).strftime("%Y%m%dT%H%M%S%fZ")
    path = ROOT / "demo/logs" / f"model-latency-{stamp}.json"
    path.write_text(json.dumps(receipt, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({**summary, "evidence": str(path)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
