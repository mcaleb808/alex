"""Ingest handler — routes through backend.common.config so it runs on
AWS (SageMaker + S3 Vectors) or GCP (OpenAI + pgvector). The Lambda
event shape is preserved so the existing API Gateway integration is
unchanged.
"""

import json
import logging
import os
import uuid
from datetime import datetime, timezone

try:
    from common.config import get_embeddings, get_vectors
except ImportError:
    from backend.common.config import get_embeddings, get_vectors

logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)

INDEX_NAME = os.environ.get("INDEX_NAME", "financial-research")


def lambda_handler(event, _context):
    """Accepts `event["body"]` (string or dict) of `{"text": str, "metadata": dict}`."""
    try:
        body = event.get("body", {})
        if isinstance(body, str):
            body = json.loads(body)

        text = body.get("text")
        metadata = body.get("metadata", {}) or {}

        if not text:
            return {
                "statusCode": 400,
                "body": json.dumps({"error": "Missing required field: text"}),
            }

        logger.info("Embedding text (len=%d): %s...", len(text), text[:80])
        embedding = get_embeddings().embed([text])[0]

        vector_id = str(uuid.uuid4())
        get_vectors().put(
            vector_id,
            embedding,
            {"text": text, "timestamp": datetime.now(timezone.utc).isoformat(), **metadata},
        )
        logger.info("Stored vector %s", vector_id)

        return {
            "statusCode": 200,
            "body": json.dumps({
                "message": "Document indexed successfully",
                "document_id": vector_id,
            }),
        }

    except Exception as exc:
        logger.exception("Ingest error")
        return {"statusCode": 500, "body": json.dumps({"error": str(exc)})}
