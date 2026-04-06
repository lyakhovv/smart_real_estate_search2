#!/usr/bin/env python3
"""CDK app entry point for Smart Real Estate Search — AgentCore Edition."""

import os

import aws_cdk as cdk
from agentcore_stack import SmartRealEstateAgentCoreStack
from website_stack import WebsiteStack

# To deploy the legacy Bedrock Agent stack instead, uncomment:
# from stack import SmartRealEstateStack

app = cdk.App()

env = cdk.Environment(region="us-east-1")

# AgentCore stack (replaces SmartRealEstateStack)
SmartRealEstateAgentCoreStack(app, "SmartRealEstateSearch", env=env)

# Website stack (unchanged)
WebsiteStack(app, "SmartRealEstateWebsite", env=env)

app.synth()
