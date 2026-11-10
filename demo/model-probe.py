"""Real configured-provider smoke check; never prints upstream response or secrets."""
import asyncio
import argparse
import datetime as dt
import json
import sys
from pathlib import Path

from openai import APIError

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend" / "src"))

from datainsight.core.config import Settings
from datainsight.integrations.llm.client import ModelGateway, ModelUnavailable


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--model")
    args = parser.parse_args()
    state = json.loads((ROOT / "demo/.runtime.json").read_text(encoding="utf-8"))
    selection = args.model or state.get("model")
    options = {"OPENAI_MODEL": selection} if selection else {}
    if state.get("model_base_url"):
        options["OPENAI_BASE_URL"] = state["model_base_url"]
    settings = Settings(_env_file=ROOT / "backend" / ".env", **options)
    gateway = ModelGateway(settings)
    gateway.client = gateway.client.with_options(timeout=30, max_retries=0)
    try:
        response = await gateway.complete(
            [{"role": "user", "content": "Return the single word OK."}],
            [{"type": "function", "function": {"name": "noop", "description": "Not needed",
              "parameters": {"type": "object", "properties": {}}}}],
        )
        result = {"real_model_probe": "PASS", "model": settings.openai_model,
                  "has_content": bool(response.get("content")),
                  "has_tool_calls": bool(response.get("tool_calls"))}
    except ModelUnavailable as exc:
        result = {"real_model_probe": "BLOCKED", "reason": str(exc)}
        # Only structured HTTP status / exception class, never body, URL, or key.
        try:
            await gateway.client.chat.completions.create(
                model=settings.openai_model,
                messages=[{"role": "user", "content": "Return OK."}],
                max_completion_tokens=32,
            )
            result["diagnostic"] = "minimal_completion_succeeded"
        except APIError as api_exc:
            result["diagnostic"] = type(api_exc).__name__
            result["http_status"] = getattr(api_exc, "status_code", None)
        except Exception as other:
            result["diagnostic"] = type(other).__name__
    finally:
        await gateway.close()
    stamp = dt.datetime.now(dt.UTC).strftime("%Y%m%dT%H%M%S%fZ")
    (ROOT / "demo/logs" / f"model-probe-{stamp}.json").write_text(
        json.dumps(result, indent=2), encoding="utf-8"
    )
    print(json.dumps(result))
    return 0 if result["real_model_probe"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
