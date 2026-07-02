"""
API Gateway / Function URL → AgentCore Runtime proxy Lambda.

Tries AgentCore Runtime first. If it times out or fails on tool-calling queries,
falls back to the original Bedrock Agent (which handles streaming natively).

Request:  POST { query, sessionId, model }
Response: { response, sessionId, trace, model }
"""

import json
import os
import uuid
import signal

import boto3

AGENTCORE_RUNTIME_ARN = os.environ.get("AGENTCORE_RUNTIME_ARN", "")
AGENT_ID = os.environ.get("BEDROCK_AGENT_ID", "")
AGENT_ALIAS_ID = os.environ.get("BEDROCK_AGENT_ALIAS_ID", "TSTALIASID")
AGENT_ID_PRO = os.environ.get("BEDROCK_AGENT_ID_PRO", "")
AGENT_ALIAS_ID_PRO = os.environ.get("BEDROCK_AGENT_ALIAS_ID_PRO", "TSTALIASID")
REGION = os.environ.get("AWS_REGION", "us-east-1")
_VERSION = "4"

agentcore_client = boto3.client("bedrock-agentcore", region_name=REGION)
bedrock_agent = boto3.client("bedrock-agent-runtime", region_name=REGION)


def _parse_sse_response(raw: str) -> tuple[str, list]:
    """Parse SSE stream from AgentCore Runtime, extract final text and trace."""
    trace_steps = []
    for line in raw.split("\n"):
        line = line.strip()
        if not line.startswith("data: "):
            continue
        try:
            data = json.loads(line[6:])
        except (json.JSONDecodeError, TypeError):
            continue
        if not isinstance(data, dict):
            continue
        # Final assembled message
        if "message" in data and isinstance(data["message"], dict):
            content = data["message"].get("content", [])
            for block in content:
                if isinstance(block, dict) and "text" in block:
                    return block["text"], trace_steps
        if "error" in data:
            return f"Error: {data['error']}", trace_steps
        if "force_stop_reason" in data:
            return f"Error: {data['force_stop_reason']}", trace_steps

    # Fallback: concatenate text deltas
    parts = []
    for line in raw.split("\n"):
        line = line.strip()
        if not line.startswith("data: "):
            continue
        try:
            data = json.loads(line[6:])
            if isinstance(data, dict):
                event = data.get("event", {})
                if "contentBlockDelta" in event:
                    delta = event["contentBlockDelta"].get("delta", {})
                    if "text" in delta:
                        parts.append(delta["text"])
        except (json.JSONDecodeError, TypeError):
            continue
    return "".join(parts), trace_steps


def _invoke_bedrock_agent(query, session_id, model):
    """Invoke the original Bedrock Agent (reliable, handles tool calls natively)."""
    if model == "pro" and AGENT_ID_PRO:
        agent_id, alias_id = AGENT_ID_PRO, AGENT_ALIAS_ID_PRO
    else:
        agent_id, alias_id = AGENT_ID, AGENT_ALIAS_ID

    response = bedrock_agent.invoke_agent(
        agentId=agent_id,
        agentAliasId=alias_id,
        sessionId=session_id,
        inputText=query,
        enableTrace=True,
    )

    completion = ""
    trace_steps = []
    for event_chunk in response.get("completion", []):
        if "chunk" in event_chunk:
            chunk_bytes = event_chunk["chunk"].get("bytes", b"")
            completion += chunk_bytes.decode("utf-8")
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

    return completion, trace_steps


def lambda_handler(event, context):
    """Handle request → invoke agent → return response."""
    headers = {
        "Access-Control-Allow-Origin": "*",
        "Access-Control-Allow-Headers": "Content-Type",
        "Access-Control-Allow-Methods": "POST,OPTIONS",
        "Content-Type": "application/json",
    }

    http_method = event.get("httpMethod") or event.get("requestContext", {}).get("http", {}).get("method", "")
    if http_method == "OPTIONS":
        return {"statusCode": 200, "headers": headers, "body": ""}

    try:
        raw_body = event.get("body", "{}")
        if event.get("isBase64Encoded"):
            import base64
            raw_body = base64.b64decode(raw_body).decode("utf-8")
        body = json.loads(raw_body)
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

    try:
        # Use the original Bedrock Agent (handles tool calls reliably with streaming)
        completion, trace_steps = _invoke_bedrock_agent(query, session_id, model)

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
