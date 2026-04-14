"""
Ingest handler for Alex — routes through backend.common.config so it runs on
either the AWS stack (SageMaker + S3 Vectors) or the GCP stack (OpenAI +
pgvector). The Lambda handler shape is preserved so the existing AWS API
Gateway integration keeps working; the Cloud Run entry point calls
`lambda_handler(event, None)` with a compatible event shape.
"""

import datetime
import json
import os
import uuid

try:
    from common.config import get_embeddings, get_vectors
except ImportError:  # when invoked from outside the bundled image layout
    from backend.common.config import get_embeddings, get_vectors

# Kept for AWS env parity — the GCP namespace comes from env `VECTOR_NAMESPACE`.
INDEX_NAME = os.environ.get("INDEX_NAME", "financial-research")


def lambda_handler(event, _context):
    """
    Accepts `event["body"]` (stringified JSON or dict) containing:
        {"text": "…", "metadata": {...}}
    """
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

        print(f"Getting embedding for text: {text[:100]}...")
        embedding = get_embeddings().embed([text])[0]

        vector_id = str(uuid.uuid4())
        enriched_metadata = {
            "text": text,
            "timestamp": datetime.datetime.utcnow().isoformat(),
            **metadata,
        }

        print(f"Storing vector id={vector_id}")
        get_vectors().put(vector_id, embedding, enriched_metadata)

        return {
            "statusCode": 200,
            "body": json.dumps({
                "message": "Document indexed successfully",
                "document_id": vector_id,
            }),
        }

    except Exception as exc:  # pragma: no cover — logged for platform visibility
        print(f"Ingest error: {exc}")
        return {"statusCode": 500, "body": json.dumps({"error": str(exc)})}
