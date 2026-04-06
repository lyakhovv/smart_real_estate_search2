"""
API Gateway → AgentCore Runtime proxy Lambda.

Thin adapter that preserves the existing frontend API contract
while routing to AgentCore Runtime instead of Bedrock Agent invoke_agent.

Request:  POST /agent { query, sessionId, model }
Response: { response, sessionId, trace, model }
"""

import json
import os
import uuid

import boto3

AGENTCORE_RUNTIME_ARN = os.environ.get("AGENTCORE_RUNTIME_ARN", "")
AGENTCORE_ENDPOINT = os.environ.get("AGENTCORE_ENDPOINT", "DEFAULT")
REGION = os.environ.get("AWS_REGION", "us-east-1")

client = boto3.client("bedrock-agent-runtime", region_name=REGION)


def lambda_handler(event, context):
    """Handle API Gateway proxy request → invoke AgentCore Runtime → return response."""
    headers = {
        "Access-Control-Allow-Origin": "*",
        "Access-Control-Allow-Headers": "Content-Type",
        "Access-Control-Allow-Methods": "POST,OPTIONS",
        "Content-Type": "application/json",
    }

    if event.get("httpMethod") == "OPTIONS":
        return {"statusCode": 200, "headers": headers, "body": ""}

    try:
        body = json.loads(event.get("body", "{}"))
    except (json.JSONDecodeError, TypeError):
        body = {}

    query = body.get("query", "").strip()
    session_id = body.get("sessionId") or str(uuid.uuid4())
    model = body.get("model", "lite")

    if not query:
        return {
            "statusCode": 400,
            "headers": headers,
            "body": json.dumps({"error": "Missing 'query' in request body"}),
        }

    if not AGENTCORE_RUNTIME_ARN:
        return {
            "statusCode": 500,
            "headers": headers,
            "body": json.dumps({"error": "AGENTCORE_RUNTIME_ARN not configured"}),
        }

    try:
        # Invoke AgentCore Runtime
        response = client.invoke_agent_runtime(
            agentRuntimeArn=AGENTCORE_RUNTIME_ARN,
            agentRuntimeEndpoint=AGENTCORE_ENDPOINT,
            sessionId=session_id,
            payload=json.dumps({
                "prompt": query,
                "sessionId": session_id,
                "model": model,
            }),
        )

        # Collect streamed response
        completion = ""
        trace_steps = []

        for chunk in response.get("completion", []):
            if "chunk" in chunk:
                completion += chunk["chunk"].get("bytes", b"").decode("utf-8")
            if "trace" in chunk:
                trace = chunk["trace"].get("trace", {})
                # Extract tool calls and reasoning from AgentCore traces
                if "toolUse" in trace:
                    trace_steps.append({
                        "type": "tool_call",
                        "tool": trace["toolUse"].get("name", ""),
                        "input": trace["toolUse"].get("input", {}),
                    })
                if "text" in trace:
                    trace_steps.append({
                        "type": "reasoning",
                        "text": trace["text"],
                    })

        return {
            "statusCode": 200,
            "headers": headers,
            "body": json.dumps({
                "response": completion,
                "sessionId": session_id,
                "trace": trace_steps,
                "model": "Nova Pro" if model == "pro" else "Nova Lite",
            }),
        }

    except Exception as e:
        print(f"AgentCore invocation error: {e}")
        return {
            "statusCode": 500,
            "headers": headers,
            "body": json.dumps({"error": str(e)}),
        }
