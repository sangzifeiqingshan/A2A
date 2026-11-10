"""Agent catalog endpoint: exposes the discovered A2A team to the workspace UI."""

from __future__ import annotations

from fastapi import APIRouter, Depends

from datainsight.api.dependencies import require_permission
from datainsight.models import User
from datainsight.orchestration.registry import configured_endpoints, discover_agents

router = APIRouter(prefix="/api/v1", tags=["agents"])


@router.get("/agents")
async def list_agents(
    _user: User = Depends(require_permission("task:read")),  # noqa: B008
) -> dict[str, object]:
    discovered = await discover_agents()
    online = {agent.key: agent for agent in discovered}
    items = []
    for endpoint in configured_endpoints():
        agent = online.get(endpoint["key"])
        items.append(
            {
                "key": endpoint["key"],
                "url": endpoint["url"],
                "online": agent is not None,
                "name": agent.name if agent else None,
                "description": agent.description if agent else None,
                "skills": agent.skills if agent else [],
            }
        )
    return {"items": items, "total": len(items), "online": len(discovered)}
