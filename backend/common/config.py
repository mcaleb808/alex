"""Cloud-provider routing layer.

Every caller that previously used `boto3` directly (for SQS, S3 Vectors,
SageMaker, or Aurora Data API) now goes through the factories in this module.
The `CLOUD_PROVIDER` env var (default "aws") selects which implementation
is returned.

- AWS path: returns the existing classes unchanged — no behavior change.
- GCP path: returns new classes from `backend.database.cloud_adapters` that
  speak to Pub/Sub, pgvector, OpenAI embeddings, and Cloud SQL respectively.

Keeps the AWS code path bit-for-bit identical when CLOUD_PROVIDER is unset.
"""

from __future__ import annotations

import os
from functools import lru_cache
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:  # for type hints only; avoids runtime import cost
    from backend.database.src.client import DataAPIClient


def cloud_provider() -> str:
    return os.environ.get("CLOUD_PROVIDER", "aws").lower()


def _import_adapters():
    """Handle both repo-root runs (`backend.database.src.cloud_adapters`) and
    Cloud Run container layouts (`database.src.cloud_adapters`)."""
    try:
        from database.src import cloud_adapters  # inside the built image (PYTHONPATH=/app)
    except ImportError:
        from backend.database.src import cloud_adapters  # repo-root invocation
    return cloud_adapters


def _import_data_api_client():
    try:
        from database.src.client import DataAPIClient
    except ImportError:
        from backend.database.src.client import DataAPIClient
    return DataAPIClient


@lru_cache(maxsize=1)
def get_db_client() -> Any:
    """Relational DB client. AWS DataAPIClient or GCP CloudSQLClient."""
    if cloud_provider() == "gcp":
        return _import_adapters().CloudSQLClient()
    return _import_data_api_client()()


@lru_cache(maxsize=1)
def get_queue():
    """Message queue for analysis jobs. AWS SQS or GCP Pub/Sub."""
    adapters = _import_adapters()
    return adapters.PubSubQueue() if cloud_provider() == "gcp" else adapters.SQSQueue()


@lru_cache(maxsize=1)
def get_vectors():
    """Vector store. AWS S3 Vectors or GCP pgvector."""
    adapters = _import_adapters()
    return adapters.PgVectorStore() if cloud_provider() == "gcp" else adapters.S3VectorsStore()


@lru_cache(maxsize=1)
def get_embeddings():
    """Embedding service. AWS SageMaker or OpenAI."""
    adapters = _import_adapters()
    return adapters.OpenAIEmbeddings() if cloud_provider() == "gcp" else adapters.SageMakerEmbeddings()
