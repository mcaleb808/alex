"""FastAPI wrappers used by the per-service Cloud Run entry points.

Each agent keeps its existing `lambda_handler(event, context)` function;
these helpers wrap it in a tiny FastAPI app so it can run on Cloud Run.
- Planner consumes Pub/Sub push messages (a different envelope shape).
- All other agents accept a direct POST from the planner with the same
  JSON payload the Lambda handler already expects.
"""

from __future__ import annotations

import base64
import json
import logging
from typing import Any, Awaitable, Callable, Dict

import anyio
from fastapi import FastAPI, HTTPException, Request

logger = logging.getLogger(__name__)

HandlerFn = Callable[[Dict[str, Any], Any], Dict[str, Any]]


def make_http_app(handler: HandlerFn, service_name: str) -> FastAPI:
    """FastAPI app that forwards POSTed JSON to a Lambda-shaped handler."""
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

        # Lambda handler is sync — push to a worker thread so the event loop
        # stays free for other in-flight requests on the same instance.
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
    """FastAPI app that decodes a Pub/Sub push envelope into a job_id call.

    Envelope shape: {"message": {"data": "<base64 json>", ...}, "subscription": "..."}.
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

        data_b64 = envelope["message"].get("data") or ""
        try:
            decoded = base64.b64decode(data_b64).decode("utf-8")
            payload = json.loads(decoded) if decoded else {}
        except (ValueError, json.JSONDecodeError) as exc:
            raise HTTPException(status_code=400, detail=f"bad data: {exc}") from exc

        job_id = payload.get("job_id")
        if not job_id:
            # Drop with 200 — malformed message isn't worth retrying.
            logger.warning("pubsub message missing job_id; dropping: %s", payload)
            return {"status": "dropped"}

        try:
            await async_runner(str(job_id))
        except Exception as exc:  # noqa: BLE001 — let Pub/Sub retry / DLQ
            logger.exception("%s failed for job %s", service_name, job_id)
            raise HTTPException(status_code=500, detail=str(exc)) from exc

        return {"status": "ok"}

    return app
