"""Hash current stage files and check exact configured secrets without printing them."""
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend/src"))
from datainsight.core.config import Settings


def main():
    paths = [
        "backend/src/datainsight/core/config.py", "backend/.env.example",
        "backend/src/datainsight/integrations/llm/client.py",
        "backend/src/datainsight/agents/intelligent.py",
        "backend/src/datainsight/integrations/a2a/server.py",
        "backend/src/datainsight/integrations/mcp/server.py",
        "backend/src/datainsight/schemas/workflow.py",
        "backend/src/datainsight/orchestration/pipeline.py",
        "backend/src/datainsight/services/analysis_workflow.py",
        "backend/tests/unit/test_llm_analysis.py",
        "backend/tests/unit/test_demo_protocol.py",
        "frontend/src/App.vue", "frontend/src/types.ts", "frontend/src/presentation.ts",
        "frontend/src/style.css", "frontend/tests/model-presentation.test.ts",
        "demo/run.py", "demo/README.md", "demo/model-probe.py", "demo/model-tool-probe.py",
        "demo/llm-verify.py", "demo/llm-browser-check.cjs", "demo/llm-diagnostic.py",
        "demo/LLM-ARCHITECTURE.md", "demo/LLM-ACCEPTANCE.md", "demo/LLM-REVIEW.md",
    ]
    files = [ROOT / name for name in paths if (ROOT / name).is_file()]
    files += list((ROOT / "demo/logs").glob("llm-*.json"))
    files += list((ROOT / "demo/logs").glob("model-probe-*.json"))
    state = json.loads((ROOT / "demo/.runtime.json").read_text(encoding="utf-8"))
    settings = Settings(_env_file=ROOT / "backend/.env")
    secrets = [settings.openai_api_key] + [state.get(name, "") for name in (
        "root_password", "app_password", "business_password", "jwt_secret", "admin_password")]
    needles = [value.encode() for value in secrets if len(value) >= 8]
    hits = []
    lines = []
    for file in files:
        data = file.read_bytes()
        if any(secret in data for secret in needles):
            hits.append(str(file.relative_to(ROOT)))
        lines.append(f"{hashlib.sha256(data).hexdigest()}  {len(data)}  {file.relative_to(ROOT).as_posix()}")
    output = ROOT / "demo/LLM-SHA256-MANIFEST.txt"
    output.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(json.dumps({"files_hashed": len(files), "exact_secret_matches": len(hits),
                      "affected_paths": hits, "manifest": str(output)}))
    return int(bool(hits))


if __name__ == "__main__":
    raise SystemExit(main())
