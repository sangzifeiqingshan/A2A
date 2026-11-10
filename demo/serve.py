"""Run one demo service in the foreground with the isolated demo environment.

Used when services must be supervised by an external process manager instead of
being spawned by `demo/run.py start`. Never prints credentials.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

DEMO = Path(__file__).resolve().parent
sys.path.insert(0, str(DEMO))
import run as demo  # noqa: E402


def main() -> None:
    if len(sys.argv) != 2 or sys.argv[1] not in demo.service_specs():
        print("usage: serve.py <" + "|".join(demo.service_specs()) + ">", file=sys.stderr)
        raise SystemExit(2)
    name = sys.argv[1]
    port, args, cwd, profile = demo.service_specs()[name]
    env = demo.env_for(demo.credentials())
    env["PYTHONUNBUFFERED"] = "1"
    if profile:
        env["AGENT_PROFILE"] = profile
        env["A2A_PORT"] = str(port)
    log = DEMO / "logs" / f"{name}.log"
    log.parent.mkdir(exist_ok=True)
    with log.open("ab") as handle:
        raise SystemExit(subprocess.call(args, cwd=cwd, env=env, stdout=handle, stderr=handle))


if __name__ == "__main__":
    main()
