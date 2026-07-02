# Infrastructure Reference -- Smart Real Estate Search

## CDK Overview

The project uses AWS CDK (Python) with two stacks deployed to `us-east-1`.

| Stack | File | Resources |
|-------|------|-----------|
| `SmartRealEstateSearch` | `infra/agentcore_stack.py` | S3, AgentCore Runtime, AgentCore Memory, Proxy Lambda, API Gateway, IAM, DeployConfig |
| `SmartRealEstateWebsite` | `infra/website_stack.py` | S3, CloudFront, S3 Deployment |

Entry point: `infra/app.py`

## SmartRealEstateSearch Stack

### S3 Vector Bucket
- Name: `smart-real-estate-vectors-{ACCOUNT_ID}`
- Encryption: S3 Managed
- Removal: DESTROY + auto-delete objects

### AgentCore Runtime
- Replaces the previous Bedrock Agent + Action Lambda architecture
- Runs the Strands Agent defined in `backend/agentcore/` (entrypoint: `main.py`)
- Deployed as a Docker container built from `backend/agentcore/Dockerfile`
- Runtime name: `smart_real_estate_agent`
- Supports versioned deployments with named endpoints (e.g. `production`)
- Each session runs in a session-isolated microVM for secure multi-tenant execution
- Model selection: `amazon.nova-lite-v1:0` (default) or `amazon.nova-pro-v1:0`
- Orchestration: Strands `Agent` with `@tool` functions, streaming via `@app.entrypoint`
- Observability: OpenTelemetry auto-configured by AgentCore
- If the CDK L2 construct (`@aws-cdk/aws-bedrock-agentcore-alpha`) is unavailable, the runtime is deployed separately via `agentcore deploy` CLI

### AgentCore Memory
- Memory name: `smart_real_estate_memory`
- Description: Session persistence and user preference learning for real estate search
- Three strategies configured in `backend/agentcore/agentcore.yaml`:
  - **summaryMemoryStrategy** (`SessionSummarizer`): Summarizes sessions per actor/session namespace
  - **userPreferenceMemoryStrategy** (`PreferenceLearner`): Learns user preferences per actor namespace
  - **semanticMemoryStrategy** (`FactExtractor`): Extracts and stores facts per actor namespace
- Integrated via `AgentCoreMemorySessionManager` in the Strands Agent

### Proxy Lambda (`AgentCoreProxy`)
- Runtime: Python 3.12
- Handler: `agentcore_proxy.lambda_handler`
- Memory: 1024 MB
- Timeout: 120 seconds
- Provisioned Concurrency: 1 (via alias `live`)
- Environment: `AGENTCORE_RUNTIME_ARN`, `AGENTCORE_ENDPOINT`
- Permissions: `bedrock:InvokeAgentRuntime`, `bedrock:InvokeAgent`
- Preserves existing frontend API contract (POST /agent with `query`, `sessionId`, `model`)

### API Gateway
- Type: REST API
- Name: `SmartRealEstateAgentAPI`
- CORS: All origins, POST + OPTIONS
- Route: `POST /agent` -> AgentCore Proxy Lambda alias

### DeployConfig (BucketDeployment)
- Writes `config.js` to the website S3 bucket
- Content: `window.SRES_API_URL = "<ApiUrl>";`
- `prune=False` -- avoids deleting other files in the bucket
- References the website bucket by name (imported via `WEBSITE_BUCKET` env var or default)

### IAM Roles
- **AgentCore Runtime execution role**: Bedrock InvokeModel (Nova Lite, Nova Pro, Titan Embeddings), S3 read on vector bucket, AgentCore Memory access (CreateMemory, GetMemory, ListMemories, CreateMemoryEvent, RetrieveMemories)
- **Proxy Lambda execution role**: Auto-created by CDK with scoped policies (InvokeAgentRuntime)

## SmartRealEstateWebsite Stack

### S3 Site Bucket
- Public access: BLOCK_ALL
- Encryption: S3 Managed
- Removal: DESTROY + auto-delete objects

### CloudFront Distribution
- Origin: S3 with Origin Access Control (OAC)
- Protocol: HTTPS redirect
- Cache: CACHING_OPTIMIZED policy
- Default root: `index.html`
- Error handling: 403/404 -> `index.html` (SPA support)

### S3 Deployment
- Source: `frontend/` directory
- Invalidation: `/*` on every deploy

## Stack Outputs

### SmartRealEstateSearch
| Output | Description |
|--------|-------------|
| `ApiUrl` | API Gateway URL |
| `AgentCoreRuntimeArn` | AgentCore Runtime ARN |
| `AgentCoreMemoryId` | AgentCore Memory ID |
| `VectorBucketName` | S3 Vector Bucket name |

### SmartRealEstateWebsite
| Output | Description |
|--------|-------------|
| `WebsiteURL` | CloudFront URL |
| `DistributionId` | CloudFront Distribution ID |
| `BucketName` | S3 website bucket name |

## Lambda Build Process

Only the thin proxy Lambda needs building at CDK synth time (no numpy or heavy dependencies):

1. Creates `.lambda_build/` directory
2. Copies all files from `backend/lambda/` into it
3. The proxy Lambda (`agentcore_proxy.py`) is a lightweight adapter with no special native dependencies

The Strands Agent code is packaged as a Docker image for AgentCore Runtime via the Dockerfile in `backend/agentcore/`. The image is built from a `python:3.12-slim` base, installs dependencies from `backend/agentcore/requirements.txt`, and copies agent code plus shared data modules from `backend/mcp_server/`.
