# Architecture Guide -- Smart Real Estate Search

## System Overview

Smart Real Estate Search is a serverless, agentic real estate application that uses natural language to search properties via semantic vector similarity. It combines Amazon Bedrock AgentCore Runtime with Strands Agents, Amazon S3 Vectors, AgentCore Memory, AgentCore Observability, and MCP (Model Context Protocol) servers into a cost-effective architecture. The AgentCore Gateway enables production MCP server registration and semantic tool discovery. Live weather data comes from the Open-Meteo API, and live walkability/transit/bike scores come from the Walk Score API (with cached fallback).

```
+----------------+     HTTPS      +----------------+    OAC     +----------------+
|    Browser     | -------------> |   CloudFront   |----------->|  S3 (Static)   |
|  (index.html)  |                |  (CDN + TLS)   |            |  Website       |
|  (config.js)   |                +----------------+            +--+-------------+
+-------+--------+                                                 |
        |                                                   config.js auto-
        | POST /agent                                       injected by CDK
        v
+----------------+   Invoke    +---------------------+  Invoke   +---------------------------+
|  API Gateway   |------------>| AgentCore Proxy     |---------->| AgentCore Runtime         |
|  (REST)        |             | Lambda              |           | (Strands Agent)           |
+----------------+             | (agentcore_proxy.py)|           | Nova Lite / Nova Pro      |
                               +---------------------+           | model param selects       |
                                                                 +------------+--------------+
                                                                              |
                                                                   @tool functions (direct)
                                                                              |
                                      +----------------+----------------+-----+----------+
                                      |                |                |                |
                                      v                v                v                v
                               +--------------+ +--------------+ +-------------+ +-------------+
                               | Open-Meteo   | | Walk Score   | | Titan Embed | |  S3 Bucket  |
                               | (Weather)    | | (Walkability)| | v2 (Embed)  | |  (Vectors)  |
                               +--------------+ +--------------+ +-------------+ +-------------+

                               +--------------------+          +-------------------------+
                               | AgentCore Memory   |          | AgentCore Observability  |
                               | (Session +         |          | (OpenTelemetry auto-     |
                               |  Preferences)      |          |  configured tracing)     |
                               +--------------------+          +-------------------------+
```

## Component Details

### 1. Presentation Tier

| Component | Resource | Purpose |
|-----------|----------|---------|
| CloudFront | Distribution | CDN with HTTPS, Origin Access Control |
| S3 Website Bucket | Private, `BLOCK_ALL` public access | Hosts `frontend/index.html` and `config.js` |
| API Gateway | REST API, CORS enabled | Routes `POST /agent` to AgentCore Proxy Lambda |
| config.js | Auto-deployed by CDK backend stack | Sets `window.SRES_API_URL` so the frontend discovers the API automatically |

The frontend is a single-page app (`index.html`) that provides:
- Natural language property search via Strands Agent on AgentCore Runtime
- Neighborhood intelligence dashboard (crime, schools, walkability, weather)
- External Redfin MCP search integration
- Cost-benefit analysis with ROI metrics

API URL configuration is automatic: the CDK backend stack writes a `config.js` file (containing `window.SRES_API_URL`) to the website S3 bucket at deploy time. The frontend loads it via `<script src="config.js">` -- no manual localStorage setup is needed.

### 2. Agent Orchestration Tier

| Component | File | Purpose |
|-----------|------|---------|
| AgentCore Proxy Lambda | `backend/lambda/agentcore_proxy.py` | Thin adapter that preserves the existing frontend API contract (`POST /agent` with `{ query, sessionId, model }`) while routing requests to AgentCore Runtime. Collects streamed response chunks and trace data (reasoning, tool calls). |
| Strands Agent (AgentCore Runtime) | `backend/agentcore/main.py` | Single Strands Agent running on AgentCore Runtime. Accepts a `model` parameter to select Nova Lite or Nova Pro at runtime — no need for separate agents. Uses `@app.entrypoint` from `bedrock_agentcore` for managed lifecycle. |
| @tool Functions | `backend/agentcore/tools.py` | 7 Strands `@tool` functions that replace the former Action Lambda. Each tool is self-describing via its docstring and type hints. Tools are invoked directly by the agent — no Lambda action group or OpenAPI schema needed. |
| AgentCore Memory | Configured in `agentcore.yaml` | Session persistence and user preference learning with 3 memory strategies: **SessionSummarizer** (conversation summaries), **PreferenceLearner** (user preference extraction), **FactExtractor** (semantic fact storage). Integrated via `AgentCoreMemorySessionManager` from `bedrock_agentcore.memory`. |
| AgentCore Observability | Auto-configured | OpenTelemetry tracing auto-configured by AgentCore Runtime. Traces agent reasoning, tool calls, and latency without manual instrumentation. |

#### Dual-Model Toggle (Single Agent)

The system deploys a single Strands Agent on AgentCore Runtime that handles both models:

- **Nova Lite** (`amazon.nova-lite-v1:0`) -- Default. Faster responses, lower latency.
- **Nova Pro** (`amazon.nova-pro-v1:0`) -- Deeper reasoning for complex or multi-step queries.

The `model` parameter in the request (`"lite"` or `"pro"`) selects the Bedrock model ID at runtime. The agent is constructed with `model=f"bedrock/{model_id}"`, so a single agent definition serves both models — no need for two separate Bedrock Agents or duplicate configuration. The JSON response includes a `model` field (e.g., `"Nova Lite"` or `"Nova Pro"`) indicating which model handled the request.

#### Request Flow

1. Frontend sends `POST /agent` with `{ "query": "...", "sessionId": "...", "model": "lite"|"pro" }`
2. AgentCore Proxy Lambda forwards the request to AgentCore Runtime (via `invoke_agent_runtime`)
3. Strands Agent reasons about which `@tool` functions to call
4. Agent invokes `@tool` functions directly (no Lambda action group, no OpenAPI schema)
5. `@tool` functions query S3 Vectors, call Open-Meteo and Walk Score APIs in parallel
6. AgentCore Memory stores the conversation and extracts user preferences
7. Agent streams response back through the proxy Lambda to the frontend

#### Parallel API Calls

The `@tool` functions use `concurrent.futures.ThreadPoolExecutor` to minimize latency:
- For each neighborhood, weather (Open-Meteo) and walkability (Walk Score) are fetched in parallel (2 workers).
- Across neighborhoods, enrichment runs in parallel with up to 5 workers.
- This applies to both `search_properties` (enriching all result neighborhoods) and `get_neighborhood_info` (single neighborhood).

### 3. External API Integrations

| API | Used By | Purpose | Auth |
|-----|---------|---------|------|
| Open-Meteo | @tool functions, MCP Server | Live weather: temperature, humidity, wind speed, UV index, rain, 7-day forecast | None (free, no key) |
| Walk Score | @tool functions, MCP Server | Live walk, transit, and bike scores for neighborhoods | `WALKSCORE_API_KEY` env var. Falls back to cached data if unset |

The `@tool` functions include weather data (current conditions, today's high/low, rain, UV) in `search_properties` and `get_neighborhood_info` responses. The frontend renders this in the neighborhood intelligence panel.

### 4. Storage & AI Tier

| Component | Details |
|-----------|---------|
| S3 Vectors | 1024-dimensional Titan embeddings, cosine similarity search |
| Titan Embeddings v2 | `amazon.titan-embed-text-v2:0`, 1024 dimensions, normalized |
| S3 Vector Bucket | `smart-real-estate-vectors-{ACCOUNT_ID}`, stores JSON per property |

Vector storage format (`vectors/properties/{prop_id}.json`):
```json
{
  "vector": [0.123, -0.456, ...],
  "metadata": {
    "id": "prop_001",
    "type": "Luxury Single Family Home",
    "location": "Seattle, WA",
    "price": 2850000,
    "bedrooms": 5,
    ...
  }
}
```

### 5. MCP Tool Layer

The FastMCP server (`backend/mcp_server/server.py`) exposes 8 tools:

| Tool | Data Source | Description |
|------|-----------|-------------|
| `search_properties` | Titan + S3 Vectors | Semantic search with optional filters (location, price, bedrooms, type) |
| `get_property_details` | In-memory | Full listing by property ID |
| `get_recommendations` | Titan embeddings | Similar properties via cosine similarity |
| `get_market_stats` | In-memory | Price analytics per location (avg, median, min, max) |
| `get_weather` | Open-Meteo API | Live weather + 7-day forecast (free, no API key) |
| `get_crime_stats` | Simulated data | Safety scores, crime rates, trends per neighborhood |
| `get_area_info` | Walk Score API / cached | Schools, walkability, transit, bike scores. Live via Walk Score API when `WALKSCORE_API_KEY` is set, cached otherwise |
| `get_neighborhood_report` | All sources | Comprehensive report combining weather, crime, schools, and walkability |

MCP servers can now be registered via AgentCore Gateway for production use, enabling semantic tool discovery and centralized access control across agents.

External MCP servers (configured in `config/mcp_config.json`, disabled by default):
- `real-estate-redfin` -- Live Redfin listings via Apify
- `openstreetmap` -- Geocoding and nearby search
- `weather` -- Dedicated weather MCP server

### 6. API Schema

The OpenAPI action group schema (`infra/agent_api_schema.json`) is no longer needed for agent orchestration. Strands `@tool` functions are self-describing via their docstrings and type hints — the agent discovers tool signatures automatically at runtime. The schema file is retained in the repository for reference but is not used by AgentCore Runtime.

The 7 `@tool` functions in `backend/agentcore/tools.py`:

| Tool | Description |
|------|-------------|
| `search_properties` | Semantic search with filters + neighborhood enrichment |
| `get_property_details` | Full listing by property ID |
| `get_market_stats` | Price analytics for a location |
| `get_neighborhood_info` | Crime, walkability, schools, and live weather for a neighborhood |
| `get_recommendations` | Similar properties via embedding similarity |
| `get_weather` | Current weather + 7-day forecast |
| `get_crime_stats` | Safety scores and crime statistics |

### 7. Supporting Services

| Service | Purpose |
|---------|---------|
| IAM | Fine-grained roles: Bedrock invoke, S3 read/write, AgentCore Runtime execution, AgentCore Memory access |
| CloudWatch | Logs and monitoring (also receives AgentCore Observability traces) |
| AWS CDK | Infrastructure as Code (2 stacks) |
| CloudFormation | Deployed stacks |

## AgentCore Services

### Runtime
AgentCore Runtime hosts the Strands Agent in managed microVMs with session isolation. Key features:
- **Versioned deployments**: each `agentcore deploy` creates an immutable version; endpoints are pinned to a specific version
- **Auto-scaling**: scales from zero to handle concurrent sessions
- **Session isolation**: each invocation runs in its own sandboxed environment
- **Container-based**: uses `backend/agentcore/Dockerfile` for reproducible builds

### Memory
AgentCore Memory provides session persistence and preference learning, integrated via `AgentCoreMemorySessionManager` from `bedrock_agentcore.memory`. Three strategies are configured in `agentcore.yaml`:

| Strategy | Namespace | Purpose |
|----------|-----------|---------|
| **SessionSummarizer** | `/summaries/{actorId}/{sessionId}/` | Summarizes conversations for long-term context |
| **PreferenceLearner** | `/preferences/{actorId}/` | Extracts and stores user preferences (e.g., preferred neighborhoods, price ranges) |
| **FactExtractor** | `/facts/{actorId}/` | Stores semantic facts from conversations for retrieval |

Memory is queried at the start of each session to retrieve relevant preferences and history, enabling personalized responses across sessions.

### Gateway
AgentCore Gateway enables production registration of MCP servers for semantic tool discovery. MCP servers (like the FastMCP server in `backend/mcp_server/`) can be registered with the Gateway, allowing agents to discover and invoke tools across organizational boundaries with centralized access control.

### Observability
AgentCore Runtime auto-configures OpenTelemetry tracing for all agent operations:
- Agent reasoning steps, tool invocations, and latency are traced automatically
- Traces can be exported to Grafana, Datadog, or CloudWatch
- No manual instrumentation required — the runtime injects tracing into the Strands Agent lifecycle

### Identity
AgentCore supports IAM + Cognito + JWT authentication for runtime invocations. Cedar policies can be used for fine-grained authorization, controlling which users or roles can invoke specific agents or tools.

## CDK Stacks

### SmartRealEstateAgentCore (Backend)
Defined in `infra/agentcore_stack.py`. Creates:
- S3 vector bucket with encryption
- AgentCore Runtime (via L2 construct `@aws-cdk/aws-bedrock-agentcore-alpha` when available, or deployed separately via `agentcore deploy` CLI)
- AgentCore Memory (session persistence + preference learning with 3 strategies)
- AgentCore Proxy Lambda (1024MB, 120s timeout, provisioned concurrency). Env vars: `AGENTCORE_RUNTIME_ARN`, `AGENTCORE_ENDPOINT`
- API Gateway with CORS
- IAM roles and permissions (Bedrock invoke, S3 read, AgentCore Memory access)
- config.js deployment: writes `window.SRES_API_URL = "<api_url>"` to the website S3 bucket so the frontend auto-discovers the API endpoint

Stack outputs: `ApiUrl`, `AgentCoreRuntimeArn`, `AgentCoreMemoryId`, `VectorBucketName`

### SmartRealEstateWebsite (Frontend)
Defined in `infra/website_stack.py`. Creates:
- Private S3 bucket (BlockPublicAccess.BLOCK_ALL)
- CloudFront distribution with OAC
- S3 deployment with cache invalidation
- SPA error handling (403/404 -> index.html)

## Environment Variables

| Variable | Component | Required | Description |
|----------|-----------|----------|-------------|
| `AGENTCORE_RUNTIME_ARN` | Proxy Lambda | Yes (set by CDK) | AgentCore Runtime ARN for agent invocation |
| `AGENTCORE_ENDPOINT` | Proxy Lambda | No | AgentCore Runtime endpoint override (defaults to `DEFAULT`) |
| `AGENTCORE_MEMORY_ID` | AgentCore Runtime | Yes (set by CDK) | AgentCore Memory ID for session persistence and preference learning |
| `VECTOR_BUCKET` | AgentCore Runtime | Yes (set by CDK) | S3 bucket name for property vectors |
| `WALKSCORE_API_KEY` | AgentCore Runtime, MCP Server | No | Walk Score API key. When set, enables live walkability/transit/bike scores. When absent, cached scores are used |
| `AWS_REGION` | All components | Yes (set by AWS) | AWS region |
| `WEBSITE_BUCKET` | CDK deploy | No | Override website bucket name for config.js deployment |

## Security Model

- S3 buckets: Private, no public access. CloudFront uses OAC
- API Gateway: CORS configured for all origins (demo)
- AgentCore Runtime: IAM-scoped invocation permissions; session isolation via microVMs
- AgentCore Memory: IAM policies restrict memory access to the runtime role
- Bedrock: Scoped to specific foundation models (Nova Lite, Nova Pro, Titan Embed v2)
- Encryption: S3 managed encryption on all buckets
- Walk Score API key passed via environment variable (not hardcoded)
- AgentCore Identity: supports IAM + Cognito + JWT auth with Cedar policies for fine-grained authorization

## Data Sources Summary

| Data Type | Source | Status |
|-----------|--------|--------|
| Weather | Open-Meteo API | Live (free, no key) |
| Walkability / Transit / Bike | Walk Score API | Live when `WALKSCORE_API_KEY` is set, cached otherwise |
| Crime statistics | In-memory dictionaries | Simulated / cached |
| School ratings | In-memory dictionaries | Simulated / cached |
| Property listings | S3 Vectors + Titan embeddings | Stored, semantic search |

## Data Coverage

- 17 property listings across Seattle/WA (8) and San Francisco/CA (9)
- 17 neighborhoods with crime, walkability, school, and weather data
- 6 school districts with ratings and graduation rates
- Property types: Single Family, Condo, Townhouse, Penthouse, Duplex, Bungalow, Loft, Estate
- Price range: $425K -- $4.5M

## Related Documentation

- [API Reference](API_REFERENCE.md) -- Endpoint specs, request/response schemas, MCP tool signatures
- [Deployment Guide](DEPLOYMENT.md) -- Step-by-step setup, prerequisites, teardown, troubleshooting
- [MCP Server Guide](MCP_SERVER.md) -- Running the MCP server, client configuration, tool details, data sources
- [Infrastructure Reference](INFRASTRUCTURE.md) -- CDK stacks, resource configs, IAM roles, AgentCore deployment
