"""Utilities shared by Cloud Run entry points.

Each agent keeps its existing `lambda_handler(event, context)` function. The
Cloud Run entry points in this package wrap them in a minimal FastAPI app:
- Planner consumes Pub/Sub push messages (different envelope shape).
- All other agents receive direct HTTP POSTs from the planner with the same
  JSON payload the Lambda handler already expects.

Shared concerns (health check, Pub/Sub envelope parsing, JSON handler plumbing)
live here to keep each per-service app a few lines long.
"""

from __future__ import annotations

import base64
import json
import logging
from typing import Any, Awaitable, Callable, Dict

from fastapi import FastAPI, HTTPException, Request

logger = logging.getLogger(__name__)

HandlerFn = Callable[[Dict[str, Any], Any], Dict[str, Any]]
AsyncHandlerFn = Callable[[Dict[str, Any], Any], Awaitable[Dict[str, Any]]]


def make_http_app(handler: HandlerFn, service_name: str) -> FastAPI:
    """Build a FastAPI app that forwards POSTed JSON straight to a Lambda handler.

    Matches the tagger/reporter/charter/retirement calling convention:
    planner POSTs the same payload the Lambda handler already expects.
    """
    app = FastAPI(title=service_name)

    @app.get("/healthz")
    def healthz() -> Dict[str, str]:
        return {"status": "ok", "service": service_name}

    @app.post("/")
    async def invoke(request: Request) -> Any:
        try:
            event = await request.json()
        except json.JSONDecodeError as exc:
            raise HTTPException(status_code=400, detail=f"invalid json: {exc}") from exc

        # The existing Lambda handler is synchronous; run in thread pool so we
        # don't block the event loop on long-running CPU/IO.
        import anyio

        result = await anyio.to_thread.run_sync(handler, event, None)

        if isinstance(result, dict) and "statusCode" in result:
            body = result.get("body")
            if isinstance(body, str):
                try:
                    return json.loads(body)
                except json.JSONDecodeError:
                    return {"message": body}
            return body if body is not None else {}
        return result

    return app


def make_pubsub_app(
    async_runner: Callable[[str], Awaitable[None]],
    service_name: str,
) -> FastAPI:
    """Build a FastAPI app that receives Pub/Sub push messages.

    Pub/Sub push envelope:
        {"message": {"data": "<base64 json>", "attributes": {...}},
         "subscription": "..."}
    """
    app = FastAPI(title=service_name)

    @app.get("/healthz")
    def healthz() -> Dict[str, str]:
        return {"status": "ok", "service": service_name}

    @app.post("/pubsub")
    async def receive(request: Request) -> Dict[str, str]:
        try:
            envelope = await request.json()
        except json.JSONDecodeError as exc:
            raise HTTPException(status_code=400, detail=f"invalid json: {exc}") from exc

        if "message" not in envelope:
            raise HTTPException(status_code=400, detail="missing message")

        msg = envelope["message"]
        data_b64 = msg.get("data") or ""
        try:
            decoded = base64.b64decode(data_b64).decode("utf-8")
            payload = json.loads(decoded) if decoded else {}
        except (ValueError, json.JSONDecodeError) as exc:
            raise HTTPException(status_code=400, detail=f"bad data: {exc}") from exc

        job_id = payload.get("job_id")
        if not job_id:
            # Return 200 with no-op — the message is malformed, not retryable.
            logger.warning("pubsub message missing job_id; dropping: %s", payload)
            return {"status": "dropped"}

        try:
            await async_runner(str(job_id))
        except Exception as exc:  # noqa: BLE001 — surface to Pub/Sub for retry/DLQ
            logger.exception("%s failed for job %s", service_name, job_id)
            # 5xx tells Pub/Sub to retry; after max_delivery_attempts it goes to DLQ.
            raise HTTPException(status_code=500, detail=str(exc)) from exc

        return {"status": "ok"}

    return app
