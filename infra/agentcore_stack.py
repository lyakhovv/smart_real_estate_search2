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

# Bedrock L1 constructs for agent
from aws_cdk import aws_bedrock as bedrock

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
        # 2. Action Group Lambda (for Bedrock Agent tool execution)
        # -------------------------------------------------------
        lambda_build_dir = os.path.join(_DIR, "..", ".lambda_build")
        os.makedirs(lambda_build_dir, exist_ok=True)

        for f in os.listdir(_LAMBDA_DIR):
            src = os.path.join(_LAMBDA_DIR, f)
            if os.path.isfile(src):
                shutil.copy2(src, lambda_build_dir)

        # Install numpy for the action lambda
        subprocess.check_call([
            sys.executable, "-m", "pip",
            "install", "numpy",
            "--target", lambda_build_dir,
            "--upgrade", "--quiet",
            "--platform", "manylinux2014_x86_64",
            "--only-binary=:all:",
            "--python-version", "3.12",
        ])

        lambda_code = _lambda.Code.from_asset(lambda_build_dir)

        agent_lambda = _lambda.Function(
            self, "AgentHandler",
            runtime=_lambda.Runtime.PYTHON_3_12,
            handler="agent_handler.lambda_handler",
            code=lambda_code,
            timeout=Duration.seconds(60),
            memory_size=1024,
            environment={
                "VECTOR_BUCKET": vector_bucket.bucket_name,
                "WALKSCORE_API_KEY": os.environ.get("WALKSCORE_API_KEY", ""),
            },
        )
        vector_bucket.grant_read_write(agent_lambda)
        agent_lambda.add_to_role_policy(
            iam.PolicyStatement(
                actions=["bedrock:InvokeModel"],
                resources=["arn:aws:bedrock:*:*:foundation-model/amazon.titan-embed-text-v2:0"],
            )
        )
        agent_lambda.add_permission(
            "BedrockInvoke",
            principal=iam.ServicePrincipal("bedrock.amazonaws.com"),
            action="lambda:InvokeFunction",
            source_account=self.account,
        )

        # -------------------------------------------------------
        # 3. Bedrock Agents (Nova Lite + Nova Pro)
        # -------------------------------------------------------
        agent_role = iam.Role(
            self, "AgentRole",
            assumed_by=iam.ServicePrincipal("bedrock.amazonaws.com"),
            inline_policies={
                "BedrockAccess": iam.PolicyDocument(
                    statements=[
                        iam.PolicyStatement(
                            actions=["bedrock:InvokeModel"],
                            resources=["arn:aws:bedrock:*:*:foundation-model/*"],
                        ),
                    ]
                ),
            },
        )

        with open(os.path.join(_DIR, "agent_api_schema.json")) as f:
            api_schema = json.dumps(json.load(f))

        agent_instruction = (
            "You are a helpful real estate search assistant. "
            "Use searchProperties to find properties. Use getPropertyDetails for details. "
            "Use getMarketStats for price analytics. Use getNeighborhoodInfo for safety, walkability, schools. "
            "Always provide clear answers with prices, locations, and neighborhood data."
        )

        action_group_config = bedrock.CfnAgent.AgentActionGroupProperty(
            action_group_name="PropertySearch",
            action_group_executor=bedrock.CfnAgent.ActionGroupExecutorProperty(
                lambda_=agent_lambda.function_arn,
            ),
            api_schema=bedrock.CfnAgent.APISchemaProperty(payload=api_schema),
            description="Search properties, get details, market stats, neighborhood info",
        )

        cfn_agent_lite = bedrock.CfnAgent(
            self, "RealEstateAgentLite",
            agent_name="SmartRealEstateAgent-Lite",
            agent_resource_role_arn=agent_role.role_arn,
            foundation_model="amazon.nova-lite-v1:0",
            instruction=agent_instruction,
            idle_session_ttl_in_seconds=600,
            action_groups=[action_group_config],
        )
        cfn_alias_lite = bedrock.CfnAgentAlias(
            self, "RealEstateAgentAliasLite",
            agent_id=cfn_agent_lite.attr_agent_id,
            agent_alias_name="live",
        )
        cfn_alias_lite.add_dependency(cfn_agent_lite)

        cfn_agent_pro = bedrock.CfnAgent(
            self, "RealEstateAgent",
            agent_name="SmartRealEstateAgent",
            agent_resource_role_arn=agent_role.role_arn,
            foundation_model="amazon.nova-pro-v1:0",
            instruction=agent_instruction,
            idle_session_ttl_in_seconds=600,
            action_groups=[action_group_config],
        )
        cfn_alias_pro = bedrock.CfnAgentAlias(
            self, "RealEstateAgentAlias",
            agent_id=cfn_agent_pro.attr_agent_id,
            agent_alias_name="live",
        )
        cfn_alias_pro.add_dependency(cfn_agent_pro)

        # -------------------------------------------------------
        # 4. AgentCore Runtime (deployed via AgentCore CLI)
        # -------------------------------------------------------
        runtime_arn = os.environ.get("AGENTCORE_RUNTIME_ARN")
        if not runtime_arn:
            raise ValueError(
                "AGENTCORE_RUNTIME_ARN environment variable is required. "
                "Set it to your AgentCore Runtime ARN before running cdk deploy."
            )

        # -------------------------------------------------------
        # 3. AgentCore Memory (session persistence + preferences)
        # -------------------------------------------------------
        memory_id = os.environ.get("AGENTCORE_MEMORY_ID")
        if not memory_id:
            raise ValueError(
                "AGENTCORE_MEMORY_ID environment variable is required. "
                "Set it to your AgentCore Memory ID before running cdk deploy."
            )

        # -------------------------------------------------------
        # 5. Proxy Lambda (API Gateway → Bedrock Agent)
        # -------------------------------------------------------
        proxy_lambda = _lambda.Function(
            self, "AgentCoreProxy",
            runtime=_lambda.Runtime.PYTHON_3_12,
            handler="agentcore_proxy.lambda_handler",
            code=lambda_code,
            timeout=Duration.seconds(120),
            memory_size=1024,
            environment={
                "AGENTCORE_RUNTIME_ARN": runtime_arn,
                "BEDROCK_AGENT_ID": cfn_agent_lite.attr_agent_id,
                "BEDROCK_AGENT_ALIAS_ID": cfn_alias_lite.attr_agent_alias_id,
                "BEDROCK_AGENT_ID_PRO": cfn_agent_pro.attr_agent_id,
                "BEDROCK_AGENT_ALIAS_ID_PRO": cfn_alias_pro.attr_agent_alias_id,
            },
        )

        # Grant the proxy Lambda permission to invoke AgentCore Runtime and Bedrock Agent
        proxy_lambda.add_to_role_policy(
            iam.PolicyStatement(
                actions=[
                    "bedrock-agentcore:InvokeAgentRuntime",
                    "bedrock-agentcore:InvokeAgentRuntimeCommand",
                ],
                resources=[
                    f"arn:aws:bedrock-agentcore:{self.region}:{self.account}:runtime/*",
                ],
            )
        )
        proxy_lambda.add_to_role_policy(
            iam.PolicyStatement(
                actions=["bedrock:InvokeAgent"],
                resources=[
                    f"arn:aws:bedrock:{self.region}:{self.account}:agent/*",
                    f"arn:aws:bedrock:{self.region}:{self.account}:agent-alias/*",
                ],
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
            value=runtime_arn,
            description="AgentCore Runtime ARN",
        )
        CfnOutput(self, "AgentCoreMemoryId",
            value=memory_id,
            description="AgentCore Memory ID",
        )

        # -------------------------------------------------------
        # 7. Deploy config.js to website bucket with API URL
        # -------------------------------------------------------
        website_bucket_name = os.environ.get("WEBSITE_BUCKET")
        if not website_bucket_name:
            raise ValueError(
                "WEBSITE_BUCKET environment variable is required. "
                "Set it to your website S3 bucket name before running cdk deploy."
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
