"""
Smart Real Estate Search — AgentCore Runtime Entrypoint.

Replaces:
  - agent_proxy.py (Proxy Lambda → Bedrock Agent invoke_agent)
  - Bedrock Agent orchestration layer

Uses:
  - BedrockAgentCoreApp (@app.entrypoint) for managed runtime
  - Strands Agent with @tool functions for orchestration
  - AgentCore Memory for session persistence + preference learning
  - OpenTelemetry for observability (auto-configured by AgentCore)
"""

import json
import os
import uuid

from bedrock_agentcore import BedrockAgentCoreApp
from bedrock_agentcore.memory import MemoryClient
from bedrock_agentcore.memory.integrations.strands.config import (
    AgentCoreMemoryConfig,
    RetrievalConfig,
)
from bedrock_agentcore.memory.integrations.strands.session_manager import (
    AgentCoreMemorySessionManager,
)
from strands import Agent

from tools import ALL_TOOLS

# --- Config ---
REGION = os.environ.get("AWS_REGION", "us-east-1")
MEMORY_ID = os.environ.get("AGENTCORE_MEMORY_ID", "")

# Model mapping: user-facing name → Bedrock model ID
MODELS = {
    "lite": "amazon.nova-lite-v1:0",
    "pro": "amazon.nova-pro-v1:0",
}

SYSTEM_PROMPT = (
    "You are a helpful real estate search assistant. "
    "You have these tools: search_properties, get_property_details, get_market_stats, "
    "get_neighborhood_info, get_recommendations, get_weather, get_crime_stats. "
    "Use search_properties to find properties matching the user's query. "
    "Use get_property_details to get full details for a specific property. "
    "Use get_market_stats to provide price analytics for a location. "
    "IMPORTANT: After finding properties, you MUST call get_neighborhood_info for each unique "
    "neighborhood found in the search results. get_neighborhood_info returns safety scores, "
    "crime statistics, walkability scores, transit scores, bike scores, and school ratings. "
    "Do NOT use get_market_stats for safety, walkability, or school data — use get_neighborhood_info. "
    "Use get_recommendations to suggest similar properties when a user likes a specific listing. "
    "Always provide clear, structured answers with property details, prices, locations, "
    "and neighborhood intelligence (safety, walkability, schools)."
)

# --- AgentCore App ---
app = BedrockAgentCoreApp()

# Lazy-init memory client (created once, reused across invocations)
_memory_client = None


def _get_memory_client():
    global _memory_client
    if _memory_client is None and MEMORY_ID:
        _memory_client = MemoryClient(region_name=REGION)
    return _memory_client


def _build_session_manager(session_id: str, actor_id: str):
    """Build AgentCore Memory session manager for preference learning."""
    if not MEMORY_ID:
        return None
    client = _get_memory_client()
    if not client:
        return None

    config = AgentCoreMemoryConfig(
        memory_id=MEMORY_ID,
        session_id=session_id,
        actor_id=actor_id,
        retrieval=RetrievalConfig(
            query="real estate preferences and search history",
            namespace=f"/preferences/{actor_id}/",
        ),
    )
    return AgentCoreMemorySessionManager(
        agentcore_memory_config=config,
        region_name=REGION,
    )


@app.entrypoint
async def handler(request):
    """
    AgentCore Runtime entrypoint.

    Request format (matches existing frontend contract):
    {
        "prompt": "modern condo with city views under $1.5M",
        "sessionId": "optional-session-id",
        "model": "lite" | "pro",
        "actorId": "optional-user-id"
    }
    """
    # Parse request
    prompt = request.get("prompt", "").strip()
    if not prompt:
        yield json.dumps({"error": "Missing 'prompt' in request"})
        return

    session_id = request.get("sessionId") or str(uuid.uuid4())
    model_key = request.get("model", "lite")
    actor_id = request.get("actorId", "anonymous")
    model_id = MODELS.get(model_key, MODELS["lite"])

    # Build session manager for memory (if configured)
    session_manager = _build_session_manager(session_id, actor_id)

    # Create Strands Agent with selected model and tools
    agent_kwargs = {
        "system_prompt": SYSTEM_PROMPT,
        "model": f"bedrock/{model_id}",
        "tools": ALL_TOOLS,
    }
    if session_manager:
        agent_kwargs["session_manager"] = session_manager

    agent = Agent(**agent_kwargs)

    # Stream response
    try:
        async for event in agent.stream_async(prompt):
            yield event
    finally:
        # Flush any buffered memory messages
        if session_manager:
            try:
                session_manager.close()
            except Exception:
                pass


app.run()
