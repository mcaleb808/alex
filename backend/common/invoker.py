"""Planner→worker invocation shim.

Planner is the only service that calls others. AWS path: boto3
`lambda_client.invoke`. GCP path: authenticated HTTPS POST to the target
Cloud Run service with a Google-signed ID token whose audience is the
target URL.
"""

from __future__ import annotations

import json
import logging
import os
from typing import Any, Dict

try:
    from common.config import cloud_provider
except ImportError:
    from backend.common.config import cloud_provider

logger = logging.getLogger(__name__)

# `MOCK_LAMBDAS` is the AWS-side env var name; kept so existing local-dev
# scripts keep working on both clouds.
MOCK_INVOCATION = os.getenv("MOCK_LAMBDAS", "false").lower() == "true"

_AWS_FUNCTION_ENV = {
    "Tagger": "TAGGER_FUNCTION",
    "Reporter": "REPORTER_FUNCTION",
    "Charter": "CHARTER_FUNCTION",
    "Retirement": "RETIREMENT_FUNCTION",
}

_GCP_URL_ENV = {
    "Tagger": "TAGGER_URL",
    "Reporter": "REPORTER_URL",
    "Charter": "CHARTER_URL",
    "Retirement": "RETIREMENT_URL",
}


async def invoke(agent_name: str, payload: Dict[str, Any]) -> Dict[str, Any]:
    """Invoke another Alex agent and return its parsed JSON result."""
    if MOCK_INVOCATION:
        logger.info("[MOCK] Would invoke %s with %s", agent_name, json.dumps(payload)[:200])
        return {"success": True, "mock": True, "agent": agent_name}

    if cloud_provider() == "gcp":
        return await _invoke_cloud_run(agent_name, payload)
    return await _invoke_lambda(agent_name, payload)


async def _invoke_lambda(agent_name: str, payload: Dict[str, Any]) -> Dict[str, Any]:
    import boto3

    env_name = _AWS_FUNCTION_ENV.get(agent_name)
    if env_name is None:
        return {"error": f"Unknown agent: {agent_name}"}
    function_name = os.environ.get(env_name) or f"alex-{agent_name.lower()}"

    response = boto3.client("lambda").invoke(
        FunctionName=function_name,
        InvocationType="RequestResponse",
        Payload=json.dumps(payload),
    )
    return _unwrap_lambda_envelope(json.loads(response["Payload"].read()))


def _unwrap_lambda_envelope(result: Any) -> Dict[str, Any]:
    """Lambda handlers return {statusCode, body}; return just the body dict."""
    if isinstance(result, dict) and "statusCode" in result and "body" in result:
        body = result["body"]
        if isinstance(body, str):
            try:
                return json.loads(body)
            except json.JSONDecodeError:
                return {"message": body}
        return body if isinstance(body, dict) else {"result": body}
    return result if isinstance(result, dict) else {"result": result}


async def _invoke_cloud_run(agent_name: str, payload: Dict[str, Any]) -> Dict[str, Any]:
    env_name = _GCP_URL_ENV.get(agent_name)
    if env_name is None:
        return {"error": f"Unknown agent: {agent_name}"}
    target_url = os.environ.get(env_name)
    if not target_url:
        return {"error": f"{env_name} not set"}

    # The Cloud Run metadata server signs ID tokens for the running service
    # account; the audience must match the target URL.
    import google.auth.transport.requests
    import google.oauth2.id_token
    import httpx

    token = google.oauth2.id_token.fetch_id_token(
        google.auth.transport.requests.Request(), target_url
    )

    # 900s matches Cloud Run's max request timeout for long-running agents.
    async with httpx.AsyncClient(timeout=900.0) as client:
        resp = await client.post(
            target_url,
            headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
            json=payload,
        )
        resp.raise_for_status()
        try:
            return resp.json()
        except ValueError:
            return {"message": resp.text}
