"""
Local development runner for the Strands Agent.

Run this to test the agent locally without deploying to AgentCore Runtime.
Uses the same tools and system prompt as the production entrypoint.

Usage:
    python dev.py "modern condo with city views under $1.5M"
    python dev.py --model pro "waterfront homes in Seattle"
"""

import argparse
import os
import sys

# Ensure shared data modules are importable
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "mcp_server"))

from strands import Agent
from tools import ALL_TOOLS

MODELS = {
    "lite": "bedrock/amazon.nova-lite-v1:0",
    "pro": "bedrock/amazon.nova-pro-v1:0",
}

SYSTEM_PROMPT = (
    "You are a helpful real estate search assistant. "
    "You have these tools: search_properties, get_property_details, get_market_stats, "
    "get_neighborhood_info, get_recommendations, get_weather, get_crime_stats. "
    "Use search_properties to find properties matching the user's query. "
    "Use get_property_details to get full details for a specific property. "
    "Use get_market_stats to provide price analytics for a location. "
    "IMPORTANT: After finding properties, you MUST call get_neighborhood_info for each unique "
    "neighborhood found in the search results. "
    "Always provide clear, structured answers with property details, prices, locations, "
    "and neighborhood intelligence (safety, walkability, schools)."
)


def main():
    parser = argparse.ArgumentParser(description="Local dev runner for Smart Real Estate Agent")
    parser.add_argument("query", nargs="?", default=None, help="Search query")
    parser.add_argument("--model", choices=["lite", "pro"], default="lite", help="Model to use")
    parser.add_argument("--interactive", "-i", action="store_true", help="Interactive chat mode")
    args = parser.parse_args()

    model = MODELS[args.model]
    agent = Agent(system_prompt=SYSTEM_PROMPT, model=model, tools=ALL_TOOLS)

    if args.interactive or not args.query:
        print(f"Smart Real Estate Agent (local dev) — Model: {args.model}")
        print("Type 'quit' to exit.\n")
        while True:
            try:
                query = input("You: ").strip()
            except (EOFError, KeyboardInterrupt):
                break
            if query.lower() in ("quit", "exit", "q"):
                break
            if not query:
                continue
            response = agent(query)
            print(f"\nAgent: {response}\n")
    else:
        response = agent(args.query)
        print(response)


if __name__ == "__main__":
    main()
