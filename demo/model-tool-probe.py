"""Provider tool-call compatibility probe; records only safe types/status."""
import asyncio
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend" / "src"))
from datainsight.core.config import Settings
from datainsight.integrations.llm.client import ModelGateway, ModelUnavailable


async def main():
    state = json.loads((ROOT / "demo/.runtime.json").read_text(encoding="utf-8"))
    opts = {"OPENAI_MODEL": state.get("model", "gpt-5.6-terra"),
            "OPENAI_BASE_URL": state.get("model_base_url", "https://zjapi.com/v1")}
    gateway = ModelGateway(Settings(_env_file=ROOT / "backend/.env", **opts))
    try:
        result = await gateway.complete(
            [{"role": "user", "content": "Call the available tool once with a harmless read-only request."}],
            [{"type": "function", "function": {"name": "execute_readonly_sql", "description": "Read-only query",
              "parameters": {"type": "object", "properties": {"sql": {"type": "string"}}, "required": ["sql"], "additionalProperties": False}}}],
        )
        output = {"status": "PASS", "has_tool_calls": bool(result.get("tool_calls")),
                  "has_content": bool(result.get("content")),
                  "tool_call_count": len(result.get("tool_calls") or [])}
    except ModelUnavailable as exc:
        output = {"status": "BLOCKED", "reason": str(exc)}
    finally:
        await gateway.close()
    print(json.dumps(output))
    return 0 if output["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
