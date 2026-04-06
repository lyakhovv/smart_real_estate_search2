# MCP Server Guide -- Smart Real Estate Search

## Overview

The Smart Real Estate Search MCP server exposes real estate tools via the [Model Context Protocol](https://modelcontextprotocol.io/) using [FastMCP](https://github.com/jlowin/fastmcp). It can be used by the AgentCore Runtime (Strands Agent), Claude Desktop, Kiro, or any MCP-compatible client. In production, MCP servers can also be registered via AgentCore Gateway for centralized discovery, authentication, and management.

## Server Location

```
backend/mcp_server/
|-- server.py          # MCP entry point - 8 tools
|-- property_data.py   # 17 property listings (Seattle + SF)
+-- area_data.py       # Neighborhood data (crime, schools, walkability, coords)
```

## Running the Server

### Standalone (stdio mode)
```bash
cd backend/mcp_server
AWS_REGION=us-east-1 WALKSCORE_API_KEY=your_key_here python server.py
```

`WALKSCORE_API_KEY` is optional. When set, `get_area_info` fetches live walk/transit/bike scores from the Walk Score API. Without it, cached scores from `area_data.py` are used.

### With Kiro CLI
Add to your MCP config (`.kiro/mcp.json` or `~/.kiro/mcp.json`):
```json
{
  "mcpServers": {
    "smart-real-estate-search": {
      "command": "python",
      "args": ["backend/mcp_server/server.py"],
      "env": {
        "AWS_REGION": "us-east-1",
        "WALKSCORE_API_KEY": "your_key_here"
      }
    }
  }
}
```

`WALKSCORE_API_KEY` is optional -- omit it to use cached walkability data.

### With Claude Desktop
Add to `~/Library/Application Support/Claude/claude_desktop_config.json`:
```json
{
  "mcpServers": {
    "smart-real-estate-search": {
      "command": "python",
      "args": ["/full/path/to/backend/mcp_server/server.py"],
      "env": {
        "AWS_REGION": "us-east-1",
        "WALKSCORE_API_KEY": "your_key_here"
      }
    }
  }
}
```

`WALKSCORE_API_KEY` is optional -- omit it to use cached walkability data.

## Environment Variables

| Variable | Required | Description |
|----------|----------|-------------|
| `AWS_REGION` | Yes | AWS region for Bedrock embeddings (default: `us-east-1`) |
| `WALKSCORE_API_KEY` | No | Walk Score API key for live walk/transit/bike scores. Falls back to cached data when not set |

## Tools Reference

### search_properties
Semantic search using Titan embeddings with optional hard filters.

```
Input:  query="modern condo with city views", location="Seattle, WA", max_price=2000000
Output: { results: [...], total_matches: 3 }
```

Flow: Apply filters -> Generate query embedding -> Embed each candidate -> Cosine similarity -> Rank -> Return top N.

### get_property_details
Lookup a single property by ID.

```
Input:  property_id="prop_001"
Output: { id, type, location, price, bedrooms, ... }
```

### get_recommendations
Find similar properties using embedding similarity.

```
Input:  property_id="prop_001", limit=3
Output: { source: "prop_001", recommendations: [{ ..., similarity: 0.92 }] }
```

### get_market_stats
Aggregate price analytics for a location.

```
Input:  location="Seattle"
Output: { avg_price, median_price, min_price, max_price, total_listings, property_types }
```

### get_weather
Live weather from Open-Meteo API (free, no key required).

```
Input:  neighborhood="Capitol Hill"
Output: { current: { temperature_f, humidity_pct, wind_mph, condition }, forecast_7day: [...] }
```

### get_crime_stats
Safety and crime data per neighborhood.

```
Input:  neighborhood="Downtown"
Output: { safety_score: 45, violent_crime_rate: 8.1, property_crime_rate: 52.3, trend: "stable" }
```

### get_area_info
Schools, walkability, transit, and bike scores. Calls the Walk Score API for live walk/transit/bike scores when `WALKSCORE_API_KEY` is set; falls back to cached data otherwise.

```
Input:  neighborhood="Crossroads"
Output: { walkability: { walk: 68, transit: 55, bike: 52 }, schools: {...}, source: "Walk Score API (live)" }
```

When `WALKSCORE_API_KEY` is not set, `source` will be `"Cached data"`.

### get_neighborhood_report
All-in-one neighborhood intelligence combining weather, crime, schools, walkability, and local listings.

```
Input:  neighborhood="Capitol Hill"
Output: { weather, crime, walkability, schools, real_estate: { active_listings, avg_price, price_range } }
```

## AgentCore Gateway Registration

In production, MCP servers can be registered via **AgentCore Gateway** instead of local config files. The Gateway provides:

- **Semantic tool discovery** — the Strands Agent discovers available tools at runtime without hardcoded config
- **Authentication** — built-in support for OAuth, JWT, and IAM-based auth between the agent and MCP servers
- **Centralized management** — register, update, and revoke MCP servers from a single control plane

You can register servers using the `agentcore.Gateway` CDK construct or the AgentCore CLI:

```bash
# Register via CLI
aws bedrock-agentcore gateway register-mcp-server \
  --server-name smart-real-estate-search \
  --endpoint https://your-mcp-server-url \
  --auth-type IAM
```

For local development, continue using `config/mcp_config.json` or client-specific config files (Kiro, Claude Desktop) as described above.

## External MCP Servers

Configured in `config/mcp_config.json` for local development (all disabled by default). In production, these can be registered via AgentCore Gateway using the `agentcore.Gateway` CDK construct or CLI.

| Server | Type | Description |
|--------|------|-------------|
| `real-estate-redfin` | Remote (Apify) | Live Redfin listings. Requires Apify API token |
| `openstreetmap` | Local (uvx) | Geocoding, reverse geocoding, nearby search |
| `weather` | Local (python) | Dedicated weather MCP server |

To enable locally, set `"disabled": false` in the config and provide required API tokens.

## Data Sources

| Data | Source | Notes |
|------|--------|-------|
| Properties | `property_data.py` | 17 listings, hardcoded for demo |
| Crime stats | `area_data.py` | Simulated. Production: FBI Crime Data API |
| School ratings | `area_data.py` | Simulated. Production: GreatSchools API |
| Walkability | Walk Score API (live) or `area_data.py` (cached) | Live when `WALKSCORE_API_KEY` is set; cached otherwise |
| Coordinates | `area_data.py` | Real lat/lon for weather and Walk Score lookups |
| Weather | Open-Meteo API | Live data, free, no API key |

## Neighborhood Fuzzy Matching

All tools support fuzzy neighborhood resolution:
1. Exact match against known neighborhoods
2. Case-insensitive substring match
3. Match by city name (finds first property in that city, uses its neighborhood)
4. Falls back to "Downtown" (Seattle) if no match found
