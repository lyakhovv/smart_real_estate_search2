"""
CDK Stack for Smart Real Estate Search.

Creates:
  - S3 bucket for vector storage
  - Lambda function for Bedrock Agent action group
  - Bedrock Agent with action group (CfnAgent + CfnAgentActionGroup)
  - Proxy Lambda + API Gateway for frontend → Bedrock Agent communication
"""

import json
import os

from aws_cdk import (
    CfnOutput,
    Duration,
    RemovalPolicy,
    Stack,
    aws_apigateway as apigw,
    aws_bedrock as bedrock,
    aws_iam as iam,
    aws_lambda as _lambda,
    aws_s3 as s3,
    aws_s3_deployment as s3deploy,
    custom_resources as cr,
)
from constructs import Construct

_DIR = os.path.dirname(os.path.abspath(__file__))
_LAMBDA_DIR = os.path.join(_DIR, "..", "backend", "lambda")


class SmartRealEstateStack(Stack):
    def __init__(self, scope: Construct, id: str, **kwargs):
        super().__init__(scope, id, **kwargs)

        # -------------------------------------------------------
        # 1. S3 bucket for property vectors
        # -------------------------------------------------------
        vector_bucket = s3.Bucket(
            self, "VectorBucket",
            bucket_name=f"smart-real-estate-vectors-{self.account}",
            removal_policy=RemovalPolicy.DESTROY,
            auto_delete_objects=True,
            encryption=s3.BucketEncryption.S3_MANAGED,
        )

        # -------------------------------------------------------
        # 2. Action Group Lambda (called by Bedrock Agent)
        #    Bundle numpy via local pip install (no Docker needed)
        # -------------------------------------------------------
        lambda_build_dir = os.path.join(_DIR, "..", ".lambda_build")
        os.makedirs(lambda_build_dir, exist_ok=True)

        # Copy Lambda source files
        import shutil
        for f in os.listdir(_LAMBDA_DIR):
            src = os.path.join(_LAMBDA_DIR, f)
            if os.path.isfile(src):
                shutil.copy2(src, lambda_build_dir)

        # Install numpy into the build dir
        import subprocess
        import sys
        pip_cmd = os.path.join(os.path.dirname(sys.executable), "pip")
        if not os.path.exists(pip_cmd):
            pip_cmd = [sys.executable, "-m", "pip"]
        else:
            pip_cmd = [pip_cmd]

        subprocess.check_call(pip_cmd + [
            "install", "numpy",
            "--target", lambda_build_dir,
            "--upgrade", "--quiet",
            "--platform", "manylinux2014_x86_64",
            "--only-binary=:all:",
            "--python-version", "3.12",
        ])

        agent_lambda_code = _lambda.Code.from_asset(lambda_build_dir)

        agent_lambda = _lambda.Function(
            self, "AgentHandler",
            runtime=_lambda.Runtime.PYTHON_3_12,
            handler="agent_handler.lambda_handler",
            code=agent_lambda_code,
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

        # Allow Bedrock service to invoke the action group Lambda
        # Permission needed on BOTH base function and alias:
        # - Bedrock may invoke with or without qualifier
        agent_lambda.add_permission(
            "BedrockInvoke",
            principal=iam.ServicePrincipal("bedrock.amazonaws.com"),
            action="lambda:InvokeFunction",
            source_account=self.account,
        )

        # Provisioned Concurrency for agent handler to eliminate cold starts
        handler_version = agent_lambda.current_version
        handler_alias = _lambda.Alias(
            self, "AgentHandlerLive",
            alias_name="live",
            version=handler_version,
            provisioned_concurrent_executions=1,
        )
        handler_alias.add_permission(
            "BedrockInvokeAlias",
            principal=iam.ServicePrincipal("bedrock.amazonaws.com"),
            action="lambda:InvokeFunction",
            source_account=self.account,
        )

        # -------------------------------------------------------
        # 3. Bedrock Agent IAM role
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

        # -------------------------------------------------------
        # 4. Bedrock Agents (Nova Lite default + Nova Pro)
        # -------------------------------------------------------
        with open(os.path.join(_DIR, "agent_api_schema.json")) as f:
            api_schema = json.dumps(json.load(f))

        agent_instruction = (
            "You are a helpful real estate search assistant. "
            "You have these tools: searchProperties, getPropertyDetails, getMarketStats, getNeighborhoodInfo. "
            "Use searchProperties to find properties matching the user's query. "
            "Use getPropertyDetails to get full details for a specific property. "
            "Use getMarketStats to provide price analytics for a location. "
            "IMPORTANT: After finding properties, you MUST call getNeighborhoodInfo for each unique neighborhood "
            "found in the search results. getNeighborhoodInfo returns safety scores, crime statistics, "
            "walkability scores, transit scores, bike scores, and school ratings. "
            "Do NOT use getMarketStats for safety, walkability, or school data -- use getNeighborhoodInfo instead. "
            "Always provide clear, structured answers with property details, prices, locations, "
            "and neighborhood intelligence (safety, walkability, schools)."
        )

        action_group_config = bedrock.CfnAgent.AgentActionGroupProperty(
            action_group_name="PropertySearch",
            action_group_executor=bedrock.CfnAgent.ActionGroupExecutorProperty(
                lambda_=agent_lambda.function_arn,
            ),
            api_schema=bedrock.CfnAgent.APISchemaProperty(
                payload=api_schema,
            ),
            description="Search properties, get details, and market stats via S3 Vectors",
        )

        # Nova Lite agent (default -- faster)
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

        # Nova Pro agent (more capable)
        cfn_agent = bedrock.CfnAgent(
            self, "RealEstateAgent",
            agent_name="SmartRealEstateAgent",
            agent_resource_role_arn=agent_role.role_arn,
            foundation_model="amazon.nova-pro-v1:0",
            instruction=agent_instruction,
            idle_session_ttl_in_seconds=600,
            action_groups=[action_group_config],
        )

        cfn_alias = bedrock.CfnAgentAlias(
            self, "RealEstateAgentAlias",
            agent_id=cfn_agent.attr_agent_id,
            agent_alias_name="live",
        )
        cfn_alias.add_dependency(cfn_agent)

        # -------------------------------------------------------
        # 5. Proxy Lambda (API Gateway → Bedrock Agent)
        #    - 1024 MB for faster CPU (Lambda CPU scales with memory)
        #    - Provisioned Concurrency to eliminate cold starts
        # -------------------------------------------------------
        proxy_lambda = _lambda.Function(
            self, "AgentProxy",
            runtime=_lambda.Runtime.PYTHON_3_12,
            handler="agent_proxy.lambda_handler",
            code=agent_lambda_code,
            timeout=Duration.seconds(120),
            memory_size=1024,
            environment={
                "BEDROCK_AGENT_ID": cfn_agent_lite.attr_agent_id,
                "BEDROCK_AGENT_ALIAS_ID": cfn_alias_lite.attr_agent_alias_id,
                "BEDROCK_AGENT_ID_PRO": cfn_agent.attr_agent_id,
                "BEDROCK_AGENT_ALIAS_ID_PRO": cfn_alias.attr_agent_alias_id,
            },
        )

        # Provisioned Concurrency via a version + alias
        proxy_version = proxy_lambda.current_version
        proxy_alias = _lambda.Alias(
            self, "AgentProxyLive",
            alias_name="live",
            version=proxy_version,
            provisioned_concurrent_executions=1,
        )

        proxy_lambda.add_to_role_policy(
            iam.PolicyStatement(
                actions=[
                    "bedrock:InvokeAgent",
                ],
                resources=[
                    f"arn:aws:bedrock:{self.region}:{self.account}:agent/*",
                    f"arn:aws:bedrock:{self.region}:{self.account}:agent-alias/*",
                ],
            )
        )

        # -------------------------------------------------------
        # 6. API Gateway
        # -------------------------------------------------------
        api = apigw.RestApi(
            self, "AgentApi",
            rest_api_name="SmartRealEstateAgentAPI",
            description="Frontend → Bedrock Agent proxy",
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
        # Outputs
        # -------------------------------------------------------
        CfnOutput(self, "ApiUrl",
            value=api.url,
            description="API Gateway URL for the Bedrock Agent proxy",
        )
        CfnOutput(self, "AgentId",
            value=cfn_agent_lite.attr_agent_id,
            description="Bedrock Agent ID (Nova Lite - default)",
        )
        CfnOutput(self, "AgentAliasId",
            value=cfn_alias_lite.attr_agent_alias_id,
            description="Bedrock Agent Alias ID (Nova Lite)",
        )
        CfnOutput(self, "AgentIdPro",
            value=cfn_agent.attr_agent_id,
            description="Bedrock Agent ID (Nova Pro)",
        )
        CfnOutput(self, "AgentAliasIdPro",
            value=cfn_alias.attr_agent_alias_id,
            description="Bedrock Agent Alias ID (Nova Pro)",
        )
        CfnOutput(self, "VectorBucketName",
            value=vector_bucket.bucket_name,
            description="S3 Vector Bucket",
        )

        # -------------------------------------------------------
        # 8. Deploy config.js to website bucket with API URL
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
            prune=False,  # Don't delete other files in the bucket
        )
