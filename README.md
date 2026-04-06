# Smart Real Estate Search

An agentic real estate search application powered by **AWS Bedrock Agents**, **Amazon S3 Vectors**, and **MCP (Model Context Protocol)** servers.

Built by **Vadim Lyakhovich (vllyakho)**.

Based on the blog post: [Implement Vector Search for Real Estate using Amazon S3 Vectors](https://builder.aws.com/content/30qasLkqTTYRzTt7hy3pWKJPmRB/implement-vector-search-for-real-estate-using-amazon-s3-vectors)

**Live Demo:** [https://ds78hd2zwaq3t.cloudfront.net](https://ds78hd2zwaq3t.cloudfront.net)

---

## Architecture

> Full details: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)
>
> Visual diagram: open `architecture.drawio` with [draw.io](https://app.diagrams.net) | PNG: `architecture.png`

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
                           |  Agent Orchestration Tier                                     |
                           |  +----------------------------------------------------------+|
                           |  | Proxy Lambda --InvokeAgent--> Bedrock Agent --Action Grp->||
                           |  | (agent_proxy.py)              Nova Lite (default)        ||
                           |  | 1024MB, Provisioned           / Nova Pro      Action Lambda|
                           |  | Concurrency                   User-selectable (agent_    ||
                           |  |                               via UI toggle   handler.py) ||
                           |  |                                              1024MB, Prov.||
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
                           |  MCP Tool Layer (FastMCP Server)                              |
                           |  +----------------------------------------------------------+|
                           |  | Property  | Weather     | Crime  | Schools &  | Nbr      ||
                           |  | Search    | (Open-Meteo)| Stats  | Walkability| Report   ||
                           |  |                                                          ||
                           |  | Redfin MCP (External - Apify)                            ||
                           |  +----------------------------------------------------------+|
                           |                                                              |
                           |  Supporting Services          Legend:                         |
                           |  +---------------------+      Red:    User -> Static Content  |
                           |  | IAM (Roles/Policies)|      Green:  Agent Query Flow        |
                           |  | CloudWatch (Logs)   |      Purple: Bedrock Orchestration   |
                           |  | AWS CDK (IaC)       |      Green:  Data & Embedding Flow   |
                           |  | CloudFormation      |                                      |
                           |  +---------------------+      17 properties | 8 MCP tools     |
                           |                               2 CDK stacks                    |
                           +--------------------------------------------------------------+
```

### Request Flow

1. User types a natural language query (e.g., "modern condo in Seattle under $1M")
2. Frontend sends POST to API Gateway `/agent` endpoint with optional `model` parameter ("lite" or "pro")
3. **Proxy Lambda** selects the corresponding Bedrock Agent and invokes it with `enableTrace=True`
4. **Bedrock Agent** (Nova Lite default, or Nova Pro) autonomously reasons and decides which tools to call
5. Agent invokes **Action Lambda** via action group (`/search`, `/neighborhood-info`, etc.)
6. Action Lambda generates Titan embeddings, performs cosine similarity against S3 Vectors, fetches live weather (Open-Meteo) and walkability (Walk Score API) in parallel
7. Proxy Lambda returns agent response + trace steps + model name to the frontend
8. Frontend renders property cards, neighborhood intelligence (with live weather/walkability), and pipeline visualization

---

## Project Structure

```
smart-real-estate-search/
├── README.md
├── requirements.txt
├── .env                                       # API keys (gitignored)
├── architecture.drawio                    # Full architecture diagram (draw.io)
├── docs/                                  # Detailed documentation
│   ├── ARCHITECTURE.md                    # Architecture guide with component details
│   ├── API_REFERENCE.md                   # Endpoint specs, request/response schemas
│   ├── DEPLOYMENT.md                      # Step-by-step setup, prerequisites, teardown
│   ├── INFRASTRUCTURE.md                  # CDK stacks, resource configs, IAM, Lambda build
│   └── MCP_SERVER.md                      # MCP server guide, tool details, data sources
├── frontend/
│   ├── index.html                         # Single-page app with agent integration
│   └── config.js                          # Auto-generated by CDK (API URL, gitignored)
│── backend/
│   ├── lambda/
│   │   ├── agent_handler.py               # Action Group Lambda (4 endpoints)
│   │   └── agent_proxy.py                 # Proxy Lambda (API GW -> Bedrock Agent)
│   └── mcp_server/
│       ├── server.py                      # FastMCP server (8 tools, local dev)
│       ├── property_data.py               # 17 property listings (Seattle + SF)
│       └── area_data.py                   # Neighborhood data (crime, schools, walkability)
├── infra/
│   ├── app.py                             # CDK app entry point (2 stacks)
│   ├── stack.py                           # Backend stack (S3, Lambdas, Agent, API GW)
│   ├── website_stack.py                   # Frontend stack (S3 + CloudFront + OAC)
│   └── agent_api_schema.json              # OpenAPI schema for action group
├── scripts/
│   └── ingest_properties.py               # Ingest properties -> Titan embeddings -> S3 Vectors
└── config/
    └── mcp_config.json                    # MCP server definitions (4 servers)
```

---

## Bedrock Agent Tools (Action Group)

> Full API specs: [docs/API_REFERENCE.md](docs/API_REFERENCE.md)

| Tool | API Path | Description |
|------|----------|-------------|
| `searchProperties` | `/search` | Semantic vector search + filters + live weather + walkability |
| `getPropertyDetails` | `/property/{propertyId}` | Full listing details by property ID |
| `getMarketStats` | `/market-stats` | Price analytics (avg, median, min, max) per location |
| `getNeighborhoodInfo` | `/neighborhood-info` | Crime, weather, Walk Score, schools per neighborhood |

---

## MCP Servers

> Full guide: [docs/MCP_SERVER.md](docs/MCP_SERVER.md)

### Internal FastMCP Server (8 tools)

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

### External MCP Servers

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
| Bedrock Agents | Nova Lite (default, faster) + Nova Pro (deeper reasoning), user-selectable |
| Proxy Lambda | 1024 MB, 120s timeout, provisioned concurrency (1), routes to selected agent |
| Action Lambda | 1024 MB, 60s timeout, provisioned concurrency (1), NumPy, parallel API calls |
| API Gateway | REST, POST /agent, CORS all origins |
| S3 Vectors | 17 properties, 1024-dim Titan embeddings |
| CloudFront | HTTPS + OAC, caching optimized |
| External APIs | Open-Meteo (weather, free), Walk Score (walkability, API key) |
| CDK | 2 stacks: `SmartRealEstateSearch`, `SmartRealEstateWebsite` |

---

## Quick Start

> Full deployment guide: [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md)

```bash
# 1. Install
cd infra && python3 -m venv .venv && source .venv/bin/activate
pip install -r ../requirements.txt

# 2. Deploy backend (WALKSCORE_API_KEY is optional)
WALKSCORE_API_KEY=your_key_here \
JSII_SILENCE_WARNING_UNTESTED_NODE_VERSION=1 npx cdk deploy SmartRealEstateSearch \
  --app ".venv/bin/python3 app.py" --require-approval never

# 3. Ingest properties
AWS_REGION=us-east-1 .venv/bin/python3 ../scripts/ingest_properties.py

# 4. Prepare agent
aws bedrock-agent prepare-agent --agent-id <AGENT_ID> --region us-east-1

# 5. Deploy frontend
JSII_SILENCE_WARNING_UNTESTED_NODE_VERSION=1 npx cdk deploy SmartRealEstateWebsite \
  --app ".venv/bin/python3 app.py" --require-approval never

# Frontend API URL is auto-configured via config.js (deployed by backend stack)
```

---

## Deployment Info

| Resource | Value |
|----------|-------|
| Live URL | https://ds78hd2zwaq3t.cloudfront.net |
| API Gateway | https://sj3r8flyij.execute-api.us-east-1.amazonaws.com/prod/ |
| CloudFront | E3LCKFOKFMWRH9 |
| Agent (Lite) | CIDTILLCIW / alias ORTIZRBVFF (default) |
| Agent (Pro) | WG9VMXT0JV / alias TKKUJKVJLE |
| Models | Nova Lite (default, faster) + Nova Pro (deeper reasoning) |
| S3 Website | YOUR_WEBSITE_BUCKET |
| S3 Vectors | smart-real-estate-vectors-YOUR_ACCOUNT_ID |
| Region | us-east-1 |
| Properties | 17 (8 Seattle/WA + 9 San Francisco/CA) |
| Lambda Memory | 1024 MB (both) |
| Provisioned Concurrency | 1 per Lambda |

---

## Cost Summary

| Approach (1M listings, 1M queries/mo) | Monthly Cost |
|----------------------------------------|-------------|
| S3 Vectors + Bedrock Agents + MCP | ~$69/mo |
| OpenSearch Serverless | ~$695/mo |
| RDS PostgreSQL + pgvector | ~$783/mo |

**96% infrastructure savings.** Full ROI analysis on the [live demo](https://ds78hd2zwaq3t.cloudfront.net).

---

## Documentation

| Document | Description |
|----------|-------------|
| [Architecture Guide](docs/ARCHITECTURE.md) | System overview, component details, security model, data coverage |
| [API Reference](docs/API_REFERENCE.md) | Endpoint specs, request/response schemas, MCP tool signatures |
| [Deployment Guide](docs/DEPLOYMENT.md) | Prerequisites, step-by-step setup, updating, teardown, troubleshooting |
| [Infrastructure Reference](docs/INFRASTRUCTURE.md) | CDK stacks, resource configs, IAM roles, Lambda build process |
| [MCP Server Guide](docs/MCP_SERVER.md) | Running the server, client config, tool details, data sources |
