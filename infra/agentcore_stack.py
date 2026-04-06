"""
CDK Stack for Smart Real Estate Search — AgentCore Edition.

Replaces the Bedrock Agent + Lambda architecture with:
  - AgentCore Runtime (Strands Agent with @tool functions)
  - AgentCore Memory (session persistence + preference learning)
  - Thin proxy Lambda + API Gateway (preserves frontend contract)
  - S3 bucket for vector storage (unchanged)
  - CloudWatch observability (auto-configured by AgentCore)

Removed:
  - Bedrock CfnAgent / CfnAgentAlias (Nova Lite + Pro)
  - Action Group Lambda (agent_handler.py)
  - Agent IAM role for bedrock.amazonaws.com
  - OpenAPI action group schema
"""

import json
import os
import subprocess
import shutil
import sys

from aws_cdk import (
    CfnOutput,
    Duration,
    RemovalPolicy,
    Stack,
    aws_apigateway as apigw,
    aws_iam as iam,
    aws_lambda as _lambda,
    aws_s3 as s3,
    aws_s3_deployment as s3deploy,
)
from constructs import Construct

# Optional: use L2 AgentCore construct if available
try:
    import aws_cdk.aws_bedrock_agentcore_alpha as agentcore
    HAS_AGENTCORE_L2 = True
except ImportError:
    HAS_AGENTCORE_L2 = False

_DIR = os.path.dirname(os.path.abspath(__file__))
_BACKEND_DIR = os.path.join(_DIR, "..", "backend")
_LAMBDA_DIR = os.path.join(_DIR, "..", "backend", "lambda")


class SmartRealEstateAgentCoreStack(Stack):
    def __init__(self, scope: Construct, id: str, **kwargs):
        super().__init__(scope, id, **kwargs)

        # -------------------------------------------------------
        # 1. S3 bucket for property vectors (unchanged)
        # -------------------------------------------------------
        vector_bucket = s3.Bucket(
            self, "VectorBucket",
            bucket_name=f"smart-real-estate-vectors-{self.account}",
            removal_policy=RemovalPolicy.DESTROY,
            auto_delete_objects=True,
            encryption=s3.BucketEncryption.S3_MANAGED,
        )

        # -------------------------------------------------------
        # 2. AgentCore Runtime (replaces Bedrock Agent + Action Lambda)
        # -------------------------------------------------------
        if HAS_AGENTCORE_L2:
            # Use CDK L2 construct (@aws-cdk/aws-bedrock-agentcore-alpha)
            runtime = agentcore.Runtime(
                self, "RealEstateAgent",
                runtime_name="smart_real_estate_agent",
                agent_runtime_artifact=agentcore.AgentRuntimeArtifact.from_asset(
                    os.path.join(_BACKEND_DIR),
                    file="agentcore/Dockerfile",
                ),
                environment_variables={
                    "AWS_REGION": self.region,
                    "VECTOR_BUCKET": vector_bucket.bucket_name,
                    "WALKSCORE_API_KEY": os.environ.get("WALKSCORE_API_KEY", ""),
                },
            )

            # Grant Bedrock model invocation to the runtime
            runtime.add_to_role_policy(
                iam.PolicyStatement(
                    actions=["bedrock:InvokeModel"],
                    resources=[
                        "arn:aws:bedrock:*:*:foundation-model/amazon.nova-lite-v1:0",
                        "arn:aws:bedrock:*:*:foundation-model/amazon.nova-pro-v1:0",
                        "arn:aws:bedrock:*:*:foundation-model/amazon.titan-embed-text-v2:0",
                    ],
                )
            )

            # Grant S3 access for vector search
            vector_bucket.grant_read(runtime.role)

            # Grant AgentCore Memory access
            runtime.add_to_role_policy(
                iam.PolicyStatement(
                    actions=[
                        "bedrock:CreateMemory",
                        "bedrock:GetMemory",
                        "bedrock:ListMemories",
                        "bedrock:CreateMemoryEvent",
                        "bedrock:RetrieveMemories",
                    ],
                    resources=["*"],
                )
            )

            # Create production endpoint pinned to latest version
            runtime.add_endpoint("production", description="Production endpoint")

            runtime_arn = runtime.agent_runtime_arn

        else:
            # Fallback: deploy via AgentCore CLI (agentcore deploy)
            # The CDK stack creates supporting infra; runtime is deployed separately
            runtime_arn = os.environ.get("AGENTCORE_RUNTIME_ARN", "DEPLOY_VIA_CLI")

        # -------------------------------------------------------
        # 3. AgentCore Memory (session persistence + preferences)
        #    Created via AgentCore CLI or SDK; CDK outputs the ID
        # -------------------------------------------------------
        if HAS_AGENTCORE_L2:
            memory = agentcore.Memory(
                self, "AgentMemory",
                memory_name="smart_real_estate_memory",
                description="Session persistence and user preference learning for real estate search",
                memory_strategies=[
                    agentcore.ManagedMemoryStrategy(
                        agentcore.MemoryStrategyType.SUMMARIZATION,
                        name="SessionSummarizer",
                        namespaces=["/summaries/{actorId}/{sessionId}/"],
                    ),
                    agentcore.ManagedMemoryStrategy(
                        agentcore.MemoryStrategyType.USER_PREFERENCE,
                        name="PreferenceLearner",
                        namespaces=["/preferences/{actorId}/"],
                    ),
                    agentcore.ManagedMemoryStrategy(
                        agentcore.MemoryStrategyType.SEMANTIC,
                        name="FactExtractor",
                        namespaces=["/facts/{actorId}/"],
                    ),
                ],
            )
            memory_id = memory.memory_id
        else:
            memory_id = os.environ.get("AGENTCORE_MEMORY_ID", "CREATE_VIA_CLI")

        # -------------------------------------------------------
        # 4. Proxy Lambda (API Gateway → AgentCore Runtime)
        #    Preserves existing frontend API contract
        # -------------------------------------------------------
        lambda_build_dir = os.path.join(_DIR, "..", ".lambda_build")
        os.makedirs(lambda_build_dir, exist_ok=True)

        # Copy proxy Lambda source
        for f in os.listdir(_LAMBDA_DIR):
            src = os.path.join(_LAMBDA_DIR, f)
            if os.path.isfile(src):
                shutil.copy2(src, lambda_build_dir)

        proxy_lambda = _lambda.Function(
            self, "AgentCoreProxy",
            runtime=_lambda.Runtime.PYTHON_3_12,
            handler="agentcore_proxy.lambda_handler",
            code=_lambda.Code.from_asset(lambda_build_dir),
            timeout=Duration.seconds(120),
            memory_size=1024,
            environment={
                "AGENTCORE_RUNTIME_ARN": runtime_arn if isinstance(runtime_arn, str) else runtime.agent_runtime_arn,
                "AGENTCORE_ENDPOINT": "DEFAULT",
            },
        )

        # Grant the proxy Lambda permission to invoke AgentCore Runtime
        proxy_lambda.add_to_role_policy(
            iam.PolicyStatement(
                actions=[
                    "bedrock:InvokeAgentRuntime",
                    "bedrock:InvokeAgent",
                ],
                resources=["*"],
            )
        )

        # Provisioned Concurrency for the proxy
        proxy_version = proxy_lambda.current_version
        proxy_alias = _lambda.Alias(
            self, "AgentCoreProxyLive",
            alias_name="live",
            version=proxy_version,
            provisioned_concurrent_executions=1,
        )

        # -------------------------------------------------------
        # 5. API Gateway (unchanged — same /agent POST endpoint)
        # -------------------------------------------------------
        api = apigw.RestApi(
            self, "AgentApi",
            rest_api_name="SmartRealEstateAgentAPI",
            description="Frontend → AgentCore Runtime proxy",
            default_cors_preflight_options=apigw.CorsOptions(
                allow_origins=apigw.Cors.ALL_ORIGINS,
                allow_methods=["POST", "OPTIONS"],
                allow_headers=["Content-Type"],
            ),
        )

        agent_resource = api.root.add_resource("agent")
        agent_resource.add_method(
            "POST",
            apigw.LambdaIntegration(proxy_alias),
        )

        # -------------------------------------------------------
        # 6. Outputs
        # -------------------------------------------------------
        CfnOutput(self, "ApiUrl",
            value=api.url,
            description="API Gateway URL (same frontend contract)",
        )
        CfnOutput(self, "VectorBucketName",
            value=vector_bucket.bucket_name,
            description="S3 Vector Bucket",
        )
        CfnOutput(self, "AgentCoreRuntimeArn",
            value=runtime_arn if isinstance(runtime_arn, str) else runtime.agent_runtime_arn,
            description="AgentCore Runtime ARN",
        )
        CfnOutput(self, "AgentCoreMemoryId",
            value=memory_id if isinstance(memory_id, str) else memory.memory_id,
            description="AgentCore Memory ID",
        )

        # -------------------------------------------------------
        # 7. Deploy config.js to website bucket with API URL
        # -------------------------------------------------------
        website_bucket_name = os.environ.get(
            "WEBSITE_BUCKET",
            "YOUR_WEBSITE_BUCKET",
        )
        website_bucket = s3.Bucket.from_bucket_name(
            self, "WebsiteBucketRef", website_bucket_name,
        )
        config_js = f'window.SRES_API_URL = "{api.url}";'
        s3deploy.BucketDeployment(
            self, "DeployConfig",
            sources=[s3deploy.Source.data("config.js", config_js)],
            destination_bucket=website_bucket,
            prune=False,
        )
