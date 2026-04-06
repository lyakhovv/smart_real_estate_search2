"""
API Gateway → Bedrock Agent proxy Lambda.

Receives a user query from the frontend, invokes the Bedrock Agent,
collects the streamed response, and returns it as JSON.
"""

import json
import os
import uuid

import boto3

AGENT_ID = os.environ.get("BEDROCK_AGENT_ID", "")
AGENT_ALIAS_ID = os.environ.get("BEDROCK_AGENT_ALIAS_ID", "TSTALIASID")
AGENT_ID_PRO = os.environ.get("BEDROCK_AGENT_ID_PRO", "")
AGENT_ALIAS_ID_PRO = os.environ.get("BEDROCK_AGENT_ALIAS_ID_PRO", "TSTALIASID")
REGION = os.environ.get("AWS_REGION", "us-east-1")

bedrock_agent = boto3.client("bedrock-agent-runtime", region_name=REGION)


def lambda_handler(event, context):
    """Handle API Gateway proxy request → invoke Bedrock Agent → return response."""

    # CORS preflight
    headers = {
        "Access-Control-Allow-Origin": "*",
        "Access-Control-Allow-Headers": "Content-Type",
        "Access-Control-Allow-Methods": "POST,OPTIONS",
        "Content-Type": "application/json",
    }

    if event.get("httpMethod") == "OPTIONS":
        return {"statusCode": 200, "headers": headers, "body": ""}

    # Parse request
    try:
        body = json.loads(event.get("body", "{}"))
    except (json.JSONDecodeError, TypeError):
        body = {}

    query = body.get("query", "").strip()
    session_id = body.get("sessionId") or str(uuid.uuid4())
    model = body.get("model", "lite")  # "lite" (default) or "pro"

    # Pick agent based on model choice
    if model == "pro" and AGENT_ID_PRO:
        agent_id = AGENT_ID_PRO
        alias_id = AGENT_ALIAS_ID_PRO
    else:
        agent_id = AGENT_ID
        alias_id = AGENT_ALIAS_ID

    if not query:
        return {
            "statusCode": 400,
            "headers": headers,
            "body": json.dumps({"error": "Missing 'query' in request body"}),
        }

    if not agent_id:
        return {
            "statusCode": 500,
            "headers": headers,
            "body": json.dumps({"error": "BEDROCK_AGENT_ID not configured"}),
        }

    # Invoke Bedrock Agent
    try:
        response = bedrock_agent.invoke_agent(
            agentId=agent_id,
            agentAliasId=alias_id,
            sessionId=session_id,
            inputText=query,
            enableTrace=True,
        )

        # Collect streamed response chunks
        completion = ""
        trace_steps = []

        for event_chunk in response.get("completion", []):
            if "chunk" in event_chunk:
                chunk_bytes = event_chunk["chunk"].get("bytes", b"")
                completion += chunk_bytes.decode("utf-8")

            # Capture trace info if available (tool calls, reasoning)
            if "trace" in event_chunk:
                trace = event_chunk["trace"].get("trace", {})
                orchestration = trace.get("orchestrationTrace", {})

                if "invocationInput" in orchestration:
                    inv = orchestration["invocationInput"]
                    action_input = inv.get("actionGroupInvocationInput", {})
                    if action_input:
                        trace_steps.append({
                            "type": "tool_call",
                            "actionGroup": action_input.get("actionGroupName", ""),
                            "apiPath": action_input.get("apiPath", ""),
                            "parameters": {
                                p["name"]: p["value"]
                                for p in action_input.get("parameters", [])
                            },
                        })

                if "rationale" in orchestration:
                    trace_steps.append({
                        "type": "reasoning",
                        "text": orchestration["rationale"].get("text", ""),
                    })

                if "observation" in orchestration:
                    obs = orchestration["observation"]
                    action_output = obs.get("actionGroupInvocationOutput", {})
                    if action_output:
                        trace_steps.append({
                            "type": "tool_result",
                            "text": action_output.get("text", "")[:24000],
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
        print(f"Agent invocation error: {e}")
        return {
            "statusCode": 500,
            "headers": headers,
            "body": json.dumps({"error": str(e)}),
        }
