# Deployment Guide — Smart Real Estate Search (AgentCore Edition)

## Prerequisites

- AWS Account with Bedrock access (us-east-1)
- Python 3.12+
- Node.js 18+ (for CDK CLI)
- AWS CDK CLI (`npm install -g aws-cdk`)
- AgentCore CLI (`npm install -g @aws/agentcore`)
- AWS CLI configured with appropriate credentials
- Python packages: `strands-agents`, `strands-agents-tools`, `bedrock-agentcore`
- (Optional) Walk Score API key — get one at https://www.walkscore.com/professional/api.php

### API Keys

The project supports a `.env` file in the repo root for storing secrets locally.
This file is gitignored and will not be committed.

Create `.env` with any optional keys:

```bash
WALKSCORE_API_KEY=your_walkscore_api_key_here
AGENTCORE_MEMORY_ID=your_memory_id_here
```

If `WALKSCORE_API_KEY` is set, the agent will call the Walk Score API for
walkability, transit, and bike scores. If omitted, neighborhood info will
still work but without live Walk Score data.

### Required AWS Permissions

Your IAM user/role needs:
- `BedrockAgentCoreFullAccess` (managed policy — covers Runtime, Memory, and Gateway)
- `bedrock:InvokeModel` (Titan Embeddings v2, Nova Lite, Nova Pro)
- `s3:CreateBucket`, `s3:PutObject`, `s3:GetObject`
- `lambda:CreateFunction`, `lambda:UpdateFunctionCode`
- `apigateway:*` (REST API creation)
- `cloudfront:CreateDistribution`
- `iam:CreateRole`, `iam:PutRolePolicy`
- `cloudformation:*` (CDK deployment)

### Enable Bedrock Models

In the AWS Console → Bedrock → Model access, enable:
- Amazon Nova Pro v1 (agent reasoning — advanced queries)
- Amazon Nova Lite v1 (agent reasoning — default, lower latency)
- Amazon Titan Text Embeddings V2 (vector generation)

---

## Step 1: Clone and Install

```bash
git clone <repo-url> smart-real-estate-search
cd smart-real-estate-search/infra

python3 -m venv .venv
source .venv/bin/activate
pip install -r ../requirements.txt
```

Dependencies: `boto3`, `numpy`, `bedrock-agentcore`, `strands-agents`, `strands-agents-tools`, `fastmcp`, `uvicorn`

---

## Step 1b: Configure AgentCore CLI

The AgentCore CLI config file (`.bedrock_agentcore.yaml`) contains account-specific
ARNs and IDs and is **gitignored**. Set it up from the provided template:

```bash
cd backend/agentcore
cp .bedrock_agentcore.yaml.template .bedrock_agentcore.yaml
```

Then either:
- **Option A:** Edit `.bedrock_agentcore.yaml` and replace all `<YOUR_...>` placeholders with your values
- **Option B:** Run `agentcore init` to generate a fresh config for your account (recommended for new setups)

The template placeholders you need to fill:

| Placeholder | Where to find it |
|-------------|-----------------|
| `<YOUR_ACCOUNT_ID>` | `aws sts get-caller-identity --query Account` |
| `<YOUR_REGION>` | Your target region (e.g., `us-east-1`) |
| `<YOUR_LOCAL_PATH>` | Absolute path to your local clone |
| `<YOUR_EXECUTION_ROLE>` | Created by `agentcore init` or CDK stack |
| `<GENERATED_BY_CLI>` | Auto-populated when you run `agentcore deploy` |

> **Security note:** `.bedrock_agentcore.yaml` is gitignored because it contains
> your AWS account ID, IAM role ARNs, and ECR repository URLs. Only the
> `.bedrock_agentcore.yaml.template` (with placeholders) is committed.

---

## Step 2: Bootstrap CDK (first time only)

```bash
cdk bootstrap aws://<ACCOUNT_ID>/us-east-1
```

---

## Step 3: Deploy Backend Stack

Source your `.env` file (or export the variables directly) before deploying:

```bash
cd smart-real-estate-search/infra

# Option A: inline env vars
WALKSCORE_API_KEY=your_key_here \
JSII_SILENCE_WARNING_UNTESTED_NODE_VERSION=1 \
npx cdk deploy SmartRealEstateSearch \
  --app ".venv/bin/python3 app.py" \
  --require-approval never

# Option B: source from .env file
set -a && source ../.env && set +a
JSII_SILENCE_WARNING_UNTESTED_NODE_VERSION=1 \
npx cdk deploy SmartRealEstateSearch \
  --app ".venv/bin/python3 app.py" \
  --require-approval never
```

`WALKSCORE_API_KEY` is optional — the stack deploys fine without it, but
neighborhood walkability/transit/bike scores will be unavailable.

This creates:
- AgentCore Runtime (Strands Agent with `@tool` functions, replaces Bedrock Agents)
- AgentCore Memory (session persistence + user preference learning)
- S3 vector bucket (`smart-real-estate-vectors-{ACCOUNT_ID}`)
- Thin proxy Lambda + API Gateway (preserves existing frontend contract)
- IAM roles and permissions
- Auto-deploys `config.js` to the website S3 bucket with the API URL

> **Note:** If the CDK L2 construct (`@aws-cdk/aws-bedrock-agentcore-alpha`) is not
> installed, the stack creates supporting infrastructure only. You must deploy the
> AgentCore Runtime separately via the CLI (see Step 3b).

**Outputs:**
- `ApiUrl` — API Gateway endpoint for frontend
- `AgentCoreRuntimeArn` — AgentCore Runtime ARN
- `AgentCoreMemoryId` — AgentCore Memory ID
- `VectorBucketName` — S3 bucket name

---

## Step 3b: Deploy AgentCore Runtime (Alternative)

If you are not using the CDK L2 construct, deploy the agent runtime directly
via the AgentCore CLI:

```bash
cd backend/agentcore

# Local testing (runs the Strands Agent locally)
agentcore dev

# Deploy to AgentCore Runtime (production)
agentcore deploy
```

The CLI reads `.bedrock_agentcore.yaml` for configuration (runtime name, entrypoint,
environment variables, and memory settings). See Step 1b for setup instructions.
After deploying, note the Runtime ARN from the output and set `AGENTCORE_RUNTIME_ARN`
in your environment before redeploying the CDK stack so the proxy Lambda can
route to it.

---

## Step 4: Ingest Property Data

```bash
VECTOR_BUCKET=smart-real-estate-vectors-<ACCOUNT_ID> \
AWS_REGION=us-east-1 \
python3 ../scripts/ingest_properties.py
```

This script:
1. Creates the S3 bucket if it doesn't exist
2. Iterates through 17 property listings
3. Generates 1024-dim Titan embeddings for each
4. Stores `{ vector, metadata }` JSON in `vectors/properties/{id}.json`
5. Throttles at 0.5s between API calls

Expected output:
```
Created bucket: smart-real-estate-vectors-<ACCOUNT_ID>
Processing prop_001...
  Stored prop_001
...
Ingested 17/17 properties into smart-real-estate-vectors-<ACCOUNT_ID>
```

---

## Step 5: Deploy Frontend Stack

```bash
cd smart-real-estate-search/infra

JSII_SILENCE_WARNING_UNTESTED_NODE_VERSION=1 \
cdk deploy SmartRealEstateWebsite \
  --app ".venv/bin/python3 app.py" \
  --require-approval never
```

This creates:
- Private S3 bucket for static assets
- CloudFront distribution with OAC and HTTPS redirect
- Automatic deployment of `frontend/` to S3
- Cache invalidation on deploy

**Outputs:**
- `WebsiteURL` — CloudFront URL (e.g., `https://ds78hd2zwaq3t.cloudfront.net`)
- `DistributionId` — CloudFront distribution ID
- `BucketName` — S3 bucket name

### Frontend API Configuration (Automatic)

You do **not** need to manually configure the API URL. When the backend stack
deploys (Step 3), it automatically writes a `config.js` file to the website
S3 bucket containing the API Gateway URL:

```js
window.SRES_API_URL = "https://<API_ID>.execute-api.us-east-1.amazonaws.com/prod/";
```

The frontend loads this file and uses the URL automatically. If you redeploy
the backend stack and the API URL changes, `config.js` is updated in S3
on the next backend deploy.

> **Note:** `frontend/config.js` is gitignored since it contains
> deployment-specific values. The authoritative copy lives in S3, written
> by the CDK stack.

---

## Step 6: Run MCP Server Locally (Optional)

```bash
cd smart-real-estate-search/backend/mcp_server
AWS_REGION=us-east-1 python server.py
```

The MCP server runs on stdio by default (FastMCP). To use with an MCP client, configure `config/mcp_config.json`.

> **AgentCore Gateway:** If you want to expose the MCP server through AgentCore
> Gateway for centralized tool management, register it via:
> ```bash
> agentcore gateway register --name real-estate-mcp --endpoint <MCP_ENDPOINT_URL>
> ```
> This allows other AgentCore Runtimes to discover and invoke the tools.

---

## Step 7: Create AgentCore Memory

AgentCore Memory provides session persistence and user preference learning.
If you used the CDK L2 construct (Step 3), memory is created automatically.
Otherwise, create it via the CLI or SDK:

### Via CLI

```bash
agentcore memory create \
  --name smart_real_estate_memory \
  --description "Session persistence and user preference learning for real estate search"
```

### Via Python SDK

```python
from bedrock_agentcore.memory import MemoryClient

client = MemoryClient(region_name="us-east-1")
response = client.create_memory(
    name="smart_real_estate_memory",
    description="Session persistence and user preference learning",
)
memory_id = response["memoryId"]
print(f"Memory ID: {memory_id}")
```

The memory is configured with three strategies (defined in `agentcore.yaml`):

| Strategy | Purpose | Namespace |
|----------|---------|-----------|
| `summaryMemoryStrategy` | Summarizes each session for continuity | `/summaries/{actorId}/{sessionId}/` |
| `userPreferenceMemoryStrategy` | Learns user preferences over time | `/preferences/{actorId}/` |
| `semanticMemoryStrategy` | Extracts and stores factual knowledge | `/facts/{actorId}/` |

After creation, set the memory ID in your environment:

```bash
export AGENTCORE_MEMORY_ID=<memory-id-from-output>
```

Then redeploy the backend stack (Step 3) or update `.bedrock_agentcore.yaml` and run `agentcore deploy`.

---

## Updating the Frontend

After modifying `frontend/index.html`:

```bash
cd infra
cdk deploy SmartRealEstateWebsite --app ".venv/bin/python3 app.py" --require-approval never
```

CDK automatically uploads to S3 and invalidates CloudFront cache.

---

## Updating Agent Code

After modifying files in `backend/agentcore/` (e.g., `main.py`, `tools.py`):

### Via AgentCore CLI

```bash
cd backend/agentcore
agentcore deploy
```

### Via CDK (if using L2 construct)

```bash
cd infra

WALKSCORE_API_KEY=your_key_here \
JSII_SILENCE_WARNING_UNTESTED_NODE_VERSION=1 \
npx cdk deploy SmartRealEstateSearch \
  --app ".venv/bin/python3 app.py" \
  --require-approval never
```

The AgentCore Runtime packages your agent code (Dockerfile + Python files)
and deploys it as a managed container. Configuration is read from
`.bedrock_agentcore.yaml` (see Step 1b). No manual Lambda bundling or numpy
platform wheels required.

---

## Teardown

```bash
cd infra

# Destroy frontend
cdk destroy SmartRealEstateWebsite --app ".venv/bin/python3 app.py" --force

# Destroy backend (CDK-managed resources)
cdk destroy SmartRealEstateSearch --app ".venv/bin/python3 app.py" --force

# If deployed via CLI, also remove the AgentCore Runtime and Memory
agentcore runtime delete --name smart_real_estate_agent
agentcore memory delete --id <AGENTCORE_MEMORY_ID>
```

All S3 buckets have `RemovalPolicy.DESTROY` and `auto_delete_objects=True`, so they'll be cleaned up automatically.

---

## Troubleshooting

| Issue | Solution |
|-------|----------|
| `AccessDeniedException` on Bedrock | Enable Nova Pro, Nova Lite, and Titan Embeddings v2 in Bedrock model access |
| AgentCore Runtime not responding | Check runtime logs with `agentcore logs --name smart_real_estate_agent`. Verify the runtime is in `ACTIVE` state |
| Memory not persisting | Verify `AGENTCORE_MEMORY_ID` is set in the runtime environment (check `agentcore.yaml` or CDK stack outputs) |
| `AGENTCORE_RUNTIME_ARN not configured` | The proxy Lambda needs the ARN. Redeploy CDK after running `agentcore deploy`, or set the env var manually |
| CORS errors | API Gateway has `ALL_ORIGINS` CORS configured. Check browser console for specific header issues |
| Empty search results | Verify property data was ingested (Step 4). Check S3 bucket for `vectors/properties/` prefix |
| CDK synth fails | Ensure you're running from `infra/` directory with venv activated |
| No walkability scores | Verify `WALKSCORE_API_KEY` was set when deploying the backend stack |
| Frontend shows "demo mode" | Redeploy the backend stack (Step 3) — it writes `config.js` to the website bucket automatically |
| `agentcore deploy` fails | Ensure Docker is running (AgentCore builds a container image). Check `backend/agentcore/Dockerfile` |
| `agentcore` can't find config | Copy the template: `cp .bedrock_agentcore.yaml.template .bedrock_agentcore.yaml` and fill in your values (see Step 1b) |

---

## Cost Estimate

For a demo deployment (17 properties, low traffic):

| Service | Estimated Monthly Cost |
|---------|----------------------|
| S3 (vectors + website) | < $1 |
| CloudFront | < $1 |
| AgentCore Runtime | ~$5 (pay-per-invocation, no idle cost) |
| AgentCore Memory | < $1 |
| Proxy Lambda | ~$2 (thin proxy, minimal compute) |
| Bedrock Models (Nova Lite/Pro + Titan Embeddings) | ~$5 (pay per query) |
| API Gateway | < $1 |
| **Total** | **~$15/mo** |

AgentCore Runtime uses pay-per-invocation pricing with no provisioned concurrency
required, reducing idle costs compared to the previous Lambda-based architecture.

For production (1M listings, 1M queries/mo): ~$60/mo with S3 Vectors vs ~$695/mo with OpenSearch Serverless.
