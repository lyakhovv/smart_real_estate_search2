# Smart Real Estate Search — AgentCore Edition

An agentic real estate search application powered by **Amazon Bedrock AgentCore Runtime**, **Strands Agents**, **Amazon S3 Vectors**, and **MCP (Model Context Protocol)**.

Migrated from Bedrock Agents + Lambda to AgentCore — replacing Lambda plumbing with managed infrastructure, adding session memory and production observability.

Built by **Vadim Lyakhovich (vllyakho)**.

Based on the blog post: [Implement Vector Search for Real Estate using Amazon S3 Vectors](https://builder.aws.com/content/30qasLkqTTYRzTt7hy3pWKJPmRB/implement-vector-search-for-real-estate-using-amazon-s3-vectors)

**Live Demo:** [https://ds78hd2zwaq3t.cloudfront.net](https://ds78hd2zwaq3t.cloudfront.net)

---

## Architecture

> Full details: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)

```
                                                  AWS Account (us-east-1)
 End Users                 +--------------------------------------------------------------+
 +------+                  |                                                              |
 | Users|--HTTPS--+        |  Presentation Tier                                           |
 +------+         |        |  +----------------------------------------------------------+|
                  +------->|  | CloudFront --OAC--> S3 Bucket --POST /agent--> API GW    ||
                           |  | (CDN + OAC)         (Static Site)              (REST)     ||
                           |  +----------------------------------------------------------+|
                           |                              |                                |
                           |                         Invoke|                               |
                           |                              v                                |
                           |  Agent Orchestration Tier (AgentCore)                          |
                           |  +----------------------------------------------------------+|
                           |  | Proxy Lambda -----> AgentCore Runtime (Strands Agent)     ||
                           |  | (agentcore_proxy)   Nova Lite (default) / Nova Pro        ||
                           |  | Thin API adapter    model param selects at runtime        ||
                           |  |                                                          ||
                           |  |  7 @tool functions:                                      ||
                           |  |  search_properties | get_property_details | get_market_   ||
                           |  |  stats | get_neighborhood_info | get_recommendations |   ||
                           |  |  get_weather | get_crime_stats                           ||
                           |  +----------------------------------------------------------+|
                           |                              |                                |
                           |  +----------------------------------------------------------+|
                           |  | AgentCore Memory          | AgentCore Observability       ||
                           |  | Session persistence       | OpenTelemetry tracing         ||
                           |  | Preference learning       | Auto-configured               ||
                           |  | 3 strategies              | Grafana / Datadog / CW        ||
                           |  +----------------------------------------------------------+|
                           |                              |                                |
                           |                  Cosine Search| Generate Embeddings           |
                           |                              v                                |
                           |  Storage & AI Tier                                            |
                           |  +----------------------------------------------------------+|
                           |  | S3 Vectors <--1024-dim--> Titan Embeddings v2             ||
                           |  | (1024-dim)                S3 Bucket (Vector Storage)      ||
                           |  +----------------------------------------------------------+|
                           |                                                              |
                           |  External APIs & MCP                                          |
                           |  +----------------------------------------------------------+|
                           |  | Open-Meteo  | Walk Score | Redfin MCP | OpenStreetMap    ||
                           |  | (Weather)   | (Transit)  | (Apify)    | (Geocoding)      ||
                           |  | Free, no key| API key    | AgentCore Gateway registered  ||
                           |  +----------------------------------------------------------+|
                           |                                                              |
                           |  Supporting Services          17 properties | 7 @tool funcs  |
                           |  IAM | CloudWatch | CDK       8 MCP tools  | 2 CDK stacks   |
                           +--------------------------------------------------------------+
```

### Request Flow

1. User types a natural language query (e.g., "modern condo in Seattle under $1M")
2. Frontend sends POST to API Gateway `/agent` with optional `model` parameter ("lite" or "pro")
3. **Proxy Lambda** (thin adapter) forwards the request to **AgentCore Runtime**
4. **Strands Agent** (Nova Lite default, or Nova Pro) autonomously reasons and decides which `@tool` functions to call
5. `@tool` functions generate Titan embeddings, perform cosine similarity against S3 Vectors, fetch live weather (Open-Meteo) and walkability (Walk Score API) in parallel
6. **AgentCore Memory** stores the conversation and extracts user preferences for future sessions
7. Agent streams response back through the proxy Lambda to the frontend
8. Frontend renders property cards, neighborhood intelligence (with live weather/walkability), and pipeline visualization

### What Changed (Bedrock Agents → AgentCore)

| Before | After |
|--------|-------|
| Proxy Lambda (invoke_agent) | Thin proxy Lambda (API contract adapter) |
| 2 Bedrock CfnAgents (Lite + Pro) | 1 Strands Agent, model param selects at runtime |
| Action Group Lambda (4 API paths) | 7 Strands @tool functions (no Lambda) |
| OpenAPI schema (agent_api_schema.json) | @tool docstrings + type hints (self-describing) |
| No session memory | AgentCore Memory (3 strategies) |
| Custom trace collection | AgentCore Observability (OpenTelemetry auto) |
| ~500 lines Lambda plumbing | ~200 lines agent code |

---

## Project Structure

```
smart-real-estate-search/
├── README.md
├── requirements.txt
├── .env                                       # API keys (gitignored)
├── architecture.drawio                        # Full architecture diagram (draw.io)
├── docs/
│   ├── ARCHITECTURE.md                        # Architecture guide with component details
│   ├── API_REFERENCE.md                       # Endpoint specs, @tool signatures, MCP tools
│   ├── DEPLOYMENT.md                          # Step-by-step setup, prerequisites, teardown
│   ├── INFRASTRUCTURE.md                      # CDK stacks, AgentCore Runtime, IAM
│   ├── MCP_SERVER.md                          # MCP server guide, AgentCore Gateway
│   └── DEMO_TALKING_POINTS.md                 # 10-min demo script + 20 Q&A
├── frontend/
│   ├── index.html                             # Single-page app with AgentCore integration
│   └── config.js                              # Auto-generated by CDK (API URL, gitignored)
├── backend/
│   ├── agentcore/                             # ← NEW: AgentCore Runtime agent
│   │   ├── main.py                            # @app.entrypoint — AgentCore Runtime handler
│   │   ├── tools.py                           # 7 Strands @tool functions
│   │   ├── area_data.py                       # Neighborhood data (crime, schools, walkability)
│   │   ├── property_data.py                   # 17 property listings (Seattle + SF)
│   │   ├── dev.py                             # Local dev runner (interactive + CLI)
│   │   ├── Dockerfile                         # Container for AgentCore Runtime
│   │   ├── requirements.txt                   # Agent dependencies
│   │   ├── .bedrock_agentcore.yaml            # AgentCore CLI config (gitignored — account-specific)
│   │   └── .bedrock_agentcore.yaml.template   # Template with placeholders (commit this)
│   ├── lambda/
│   │   ├── agentcore_proxy.py                 # ← NEW: Thin proxy (API GW → AgentCore)
│   │   ├── agent_handler.py                   # Legacy Action Lambda (kept for rollback)
│   │   └── agent_proxy.py                     # Legacy Proxy Lambda (kept for rollback)
│   └── mcp_server/
│       ├── server.py                          # FastMCP server (8 tools, local dev)
│       ├── property_data.py                   # 17 property listings (Seattle + SF)
│       └── area_data.py                       # Neighborhood data (crime, schools, walkability)
├── infra/
│   ├── app.py                                 # CDK app entry point (2 stacks)
│   ├── agentcore_stack.py                     # ← NEW: AgentCore Runtime + Memory + Proxy
│   ├── stack.py                               # Legacy Bedrock Agent stack (kept for rollback)
│   ├── website_stack.py                       # Frontend stack (S3 + CloudFront + OAC)
│   └── agent_api_schema.json                  # Legacy OpenAPI schema (no longer used)
├── scripts/
│   └── ingest_properties.py                   # Ingest properties → Titan embeddings → S3
└── config/
    └── mcp_config.json                        # MCP server definitions (local dev)
```

---

## Strands @tool Functions (AgentCore Runtime)

> Full API specs: [docs/API_REFERENCE.md](docs/API_REFERENCE.md)

| Tool | Description |
|------|-------------|
| `search_properties` | Semantic vector search + filters + neighborhood enrichment (weather, walkability, crime, schools) |
| `get_property_details` | Full listing details by property ID |
| `get_market_stats` | Price analytics (avg, median, min, max) per location |
| `get_neighborhood_info` | Crime, weather, Walk Score, schools per neighborhood |
| `get_recommendations` | Similar properties via Titan embedding similarity |
| `get_weather` | Live weather + 7-day forecast via Open-Meteo API (free) |
| `get_crime_stats` | Safety scores, crime rates, trends per neighborhood |

---

## AgentCore Services

| Service | What It Does |
|---------|-------------|
| **Runtime** | Managed microVMs with session isolation, versioned deployments, auto-scaling, blue-green rollbacks |
| **Memory** | Session persistence + preference learning (SessionSummarizer, PreferenceLearner, FactExtractor) |
| **Gateway** | Register MCP servers for semantic tool discovery with OAuth/JWT/IAM auth |
| **Observability** | OpenTelemetry tracing auto-configured — every tool call, reasoning step, and latency traced |
| **Identity** | IAM + Cognito + JWT auth with Cedar policies for fine-grained access control |

---

## MCP Servers

> Full guide: [docs/MCP_SERVER.md](docs/MCP_SERVER.md)

### Internal FastMCP Server (8 tools, local dev)

| Tool | Description |
|------|-------------|
| `search_properties` | Semantic search via S3 Vectors + Titan embeddings |
| `get_property_details` | Full listing details by property ID |
| `get_recommendations` | Similar properties via embedding similarity |
| `get_market_stats` | Price analytics per location |
| `get_weather` | Live weather + 7-day forecast via Open-Meteo API (free) |
| `get_crime_stats` | Safety scores, crime rates, trends |
| `get_area_info` | Schools, walkability, transit, bike scores (live via Walk Score API) |
| `get_neighborhood_report` | Comprehensive neighborhood intelligence (all sources) |

### External MCP Servers (registerable via AgentCore Gateway)

| Server | Type | Tools |
|--------|------|-------|
| `real-estate-redfin` | Apify MCP | `search_redfin_properties`, `get_property_details` |
| `openstreetmap` | OSM MCP (uvx) | `geocode_address`, `reverse_geocode`, `search_nearby` |
| `weather` | Standalone | `get_weather`, `get_air_quality` |

---

## Infrastructure

> Full reference: [docs/INFRASTRUCTURE.md](docs/INFRASTRUCTURE.md)

| Component | Details |
|-----------|---------|
| AgentCore Runtime | Strands Agent, Nova Lite (default) + Nova Pro, session-isolated microVMs |
| AgentCore Memory | 3 strategies: Summarization, UserPreference, Semantic |
| Proxy Lambda | 1024 MB, 120s timeout, thin adapter to AgentCore Runtime |
| API Gateway | REST, POST /agent, CORS all origins |
| S3 Vectors | 17 properties, 1024-dim Titan embeddings |
| CloudFront | HTTPS + OAC, caching optimized |
| External APIs | Open-Meteo (weather, free), Walk Score (walkability, API key) |
| CDK | 2 stacks: `SmartRealEstateSearch` (agentcore_stack.py), `SmartRealEstateWebsite` |

---

## Quick Start

> Full deployment guide: [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md)

```bash
# 1. Install
cd infra && python3 -m venv .venv && source .venv/bin/activate
pip install -r ../requirements.txt

# 2. Deploy backend (AgentCore Runtime + Memory + Proxy + API Gateway)
set -a && source ../.env && set +a
JSII_SILENCE_WARNING_UNTESTED_NODE_VERSION=1 npx cdk deploy SmartRealEstateSearch \
  --app ".venv/bin/python3 app.py" --require-approval never

# 3. Ingest properties
AWS_REGION=us-east-1 .venv/bin/python3 ../scripts/ingest_properties.py

# 4. Deploy frontend
JSII_SILENCE_WARNING_UNTESTED_NODE_VERSION=1 npx cdk deploy SmartRealEstateWebsite \
  --app ".venv/bin/python3 app.py" --require-approval never

# 5. (Alternative) Deploy agent via AgentCore CLI
cd ../backend/agentcore
agentcore dev     # local testing
agentcore deploy  # deploy to AgentCore Runtime

# Frontend API URL is auto-configured via config.js (deployed by backend stack)
```

---

## Local Development

```bash
# Run the Strands Agent locally (interactive mode)
cd backend/agentcore
python dev.py -i

# Run with a single query
python dev.py "modern condo in Seattle with city views"

# Run with Nova Pro
python dev.py --model pro "waterfront homes under $3M"

# Run the MCP server locally
cd backend/mcp_server
AWS_REGION=us-east-1 python server.py
```

---

## Deployment Info

| Resource | Value |
|----------|-------|
| Live URL | https://ds78hd2zwaq3t.cloudfront.net |
| AgentCore Runtime | smart_real_estate_agent |
| Models | Nova Lite (default, faster) + Nova Pro (deeper reasoning) |
| Memory | smart_real_estate_memory (3 strategies) |
| Region | us-east-1 |
| Properties | 17 (8 Seattle/WA + 9 San Francisco/CA) |

> **Note:** Account-specific values (API Gateway URL, CloudFront distribution ID, S3 bucket names, account ID) are not tracked in git. See `.env` and `backend/agentcore/.bedrock_agentcore.yaml.template` for configuration.

---

## Cost Summary

| Approach (1M listings, 1M queries/mo) | Monthly Cost |
|----------------------------------------|-------------|
| S3 Vectors + AgentCore + Strands + MCP | ~$65/mo |
| OpenSearch Serverless | ~$695/mo |
| RDS PostgreSQL + pgvector | ~$783/mo |

**90-96% infrastructure savings.** AgentCore Runtime uses pay-per-invocation pricing with no provisioned concurrency — demo cost is ~$15/mo (down from ~$22/mo with Lambda provisioned concurrency). Full ROI analysis on the [live demo](https://ds78hd2zwaq3t.cloudfront.net).

---

## Key Resources

| Resource | Link |
|----------|------|
| Amazon Bedrock AgentCore | https://aws.amazon.com/bedrock/agentcore/ |
| AgentCore SDK (Python) | https://github.com/aws/bedrock-agentcore-sdk-python |
| AgentCore Samples | https://github.com/awslabs/amazon-bedrock-agentcore-samples/ |
| Strands Agents | https://strandsagents.com/ |
| AgentCore Docs | https://docs.aws.amazon.com/bedrock-agentcore/ |
| S3 Vectors Blog | https://builder.aws.com/content/30qasLkqTTYRzTt7hy3pWKJPmRB |

---

## Documentation

| Document | Description |
|----------|-------------|
| [Architecture Guide](docs/ARCHITECTURE.md) | System overview, AgentCore services, component details, security model |
| [API Reference](docs/API_REFERENCE.md) | POST /agent contract, @tool function signatures, MCP tool specs |
| [Deployment Guide](docs/DEPLOYMENT.md) | Prerequisites, step-by-step setup, AgentCore Memory, teardown |
| [Infrastructure Reference](docs/INFRASTRUCTURE.md) | CDK stacks, AgentCore Runtime, IAM roles, Docker build |
| [MCP Server Guide](docs/MCP_SERVER.md) | Running the server, AgentCore Gateway registration, tool details |
| [Demo Talking Points](docs/DEMO_TALKING_POINTS.md) | 10-min demo script + 20 prepared Q&A |
