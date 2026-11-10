"""Real A2A Agent discovery: read live Agent Cards, never a hardcoded result."""

from __future__ import annotations

import asyncio
import json
import os
from dataclasses import dataclass, field
from typing import Any

import httpx
from a2a.client import A2ACardResolver

from datainsight.agents.profiles import PROFILES, get_profile
from datainsight.integrations.a2a.server import local_url

DEFAULT_ENDPOINTS = [
    {"key": profile.key, "url": f"http://127.0.0.1:{profile.default_port}"}
    for profile in PROFILES.values()
]


@dataclass(frozen=True)
class DiscoveredAgent:
    key: str
    url: str
    name: str
    description: str
    skills: list[dict[str, Any]] = field(default_factory=list)
    card: Any = None


def configured_endpoints() -> list[dict[str, str]]:
    raw = os.environ.get("A2A_AGENTS", "").strip()
    if not raw:
        return list(DEFAULT_ENDPOINTS)
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError:
        return list(DEFAULT_ENDPOINTS)
    endpoints: list[dict[str, str]] = []
    for item in parsed if isinstance(parsed, list) else []:
        if not isinstance(item, dict):
            continue
        key = str(item.get("key", "")).strip()
        url = str(item.get("url", "")).strip()
        if key in PROFILES and url:
            try:
                local_url(url)
            except ValueError:
                continue
            endpoints.append({"key": key, "url": url})
    return endpoints or list(DEFAULT_ENDPOINTS)


async def _resolve(endpoint: dict[str, str]) -> DiscoveredAgent | None:
    try:
        async with httpx.AsyncClient(trust_env=False, timeout=8) as http:
            card = await A2ACardResolver(http, endpoint["url"]).get_agent_card()
        for interface in card.supported_interfaces:
            local_url(interface.url)
        skills = [
            {"id": skill.id, "name": skill.name, "description": skill.description}
            for skill in card.skills or []
        ]
        return DiscoveredAgent(
            key=endpoint["key"],
            url=endpoint["url"],
            name=card.name,
            description=card.description,
            skills=skills,
            card=card,
        )
    except Exception:
        return None


async def discover_agents() -> list[DiscoveredAgent]:
    """Concurrent Agent Card discovery; unreachable Agents are simply absent."""
    endpoints = configured_endpoints()
    resolved = await asyncio.gather(*(_resolve(endpoint) for endpoint in endpoints))
    return [agent for agent in resolved if agent is not None]


def agent_catalog(agents: list[DiscoveredAgent]) -> str:
    lines = []
    for agent in agents:
        profile = get_profile(agent.key)
        lines.append(
            f"- {agent.key}: {agent.name}。{agent.description}。"
            f"{profile.instructions.strip()}"
        )
    return "\n".join(lines)
