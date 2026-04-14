"""Agent→agent invocation shim.

Planner is the only service that triggers other agents. On AWS it does
`lambda_client.invoke(FunctionName=...)`. On GCP it makes authenticated HTTPS
POSTs to the target Cloud Run service with a Google-signed ID token whose
audience is the target URL.

Public surface: one async function, `invoke(agent_name, payload) -> dict`.
"""

from __future__ import annotations

import json
import logging
import os
from typing import Any, Dict

try:
    from common.config import cloud_provider  # in container (PYTHONPATH=/app)
except ImportError:
    from backend.common.config import cloud_provider  # repo-root invocation

logger = logging.getLogger(__name__)

MOCK_INVOCATION = os.getenv("MOCK_LAMBDAS", "false").lower() == "true"


async def invoke(agent_name: str, payload: Dict[str, Any]) -> Dict[str, Any]:
    """Invoke another Alex agent and return its parsed JSON result.

    `agent_name` is the logical name ("Tagger", "Reporter", "Charter",
    "Retirement"). The invoker resolves it to a Lambda name (AWS) or a Cloud
    Run URL (GCP) using the corresponding env var.
    """
    if MOCK_INVOCATION:
        logger.info("[MOCK] Would invoke %s with %s", agent_name, json.dumps(payload)[:200])
        return {"success": True, "mock": True, "agent": agent_name}

    if cloud_provider() == "gcp":
        return await _invoke_cloud_run(agent_name, payload)

    return await _invoke_lambda(agent_name, payload)


# ---------------------------------------------------------------------------
# AWS Lambda
# ---------------------------------------------------------------------------

_AWS_FUNCTION_ENV = {
    "Tagger": "TAGGER_FUNCTION",
    "Reporter": "REPORTER_FUNCTION",
    "Charter": "CHARTER_FUNCTION",
    "Retirement": "RETIREMENT_FUNCTION",
}


async def _invoke_lambda(agent_name: str, payload: Dict[str, Any]) -> Dict[str, Any]:
    import boto3

    env_name = _AWS_FUNCTION_ENV.get(agent_name)
    if env_name is None:
        return {"error": f"Unknown agent: {agent_name}"}
    function_name = os.environ.get(env_name) or f"alex-{agent_name.lower()}"

    client = boto3.client("lambda")
    response = client.invoke(
        FunctionName=function_name,
        InvocationType="RequestResponse",
        Payload=json.dumps(payload),
    )
    result = json.loads(response["Payload"].read())
    return _unwrap_lambda_envelope(result)


def _unwrap_lambda_envelope(result: Any) -> Dict[str, Any]:
    """Lambda handlers return {statusCode, body}; unwrap to just the body dict."""
    if isinstance(result, dict) and "statusCode" in result and "body" in result:
        body = result["body"]
        if isinstance(body, str):
            try:
                return json.loads(body)
            except json.JSONDecodeError:
                return {"message": body}
        return body if isinstance(body, dict) else {"result": body}
    return result if isinstance(result, dict) else {"result": result}


# ---------------------------------------------------------------------------
# GCP Cloud Run (OIDC-authenticated HTTP)
# ---------------------------------------------------------------------------

_GCP_URL_ENV = {
    "Tagger": "TAGGER_URL",
    "Reporter": "REPORTER_URL",
    "Charter": "CHARTER_URL",
    "Retirement": "RETIREMENT_URL",
}


async def _invoke_cloud_run(agent_name: str, payload: Dict[str, Any]) -> Dict[str, Any]:
    env_name = _GCP_URL_ENV.get(agent_name)
    if env_name is None:
        return {"error": f"Unknown agent: {agent_name}"}
    target_url = os.environ.get(env_name)
    if not target_url:
        return {"error": f"{env_name} not set"}

    # Mint a Google-signed ID token with audience=target_url.
    # Works on Cloud Run because the metadata server signs tokens for the
    # service's runtime service account.
    import google.auth.transport.requests
    import google.oauth2.id_token
    import httpx

    auth_req = google.auth.transport.requests.Request()
    token = google.oauth2.id_token.fetch_id_token(auth_req, target_url)

    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
    }

    # Cloud Run default max timeout is 300s; agents can run longer, so give
    # 900s on the HTTP client to match Cloud Run's max request timeout.
    async with httpx.AsyncClient(timeout=900.0) as client:
        resp = await client.post(target_url, headers=headers, json=payload)
        resp.raise_for_status()
        try:
            return resp.json()
        except ValueError:
            return {"message": resp.text}
