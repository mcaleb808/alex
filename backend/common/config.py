"""Cloud-provider routing layer.

Callers that previously used `boto3` (for SQS, S3 Vectors, SageMaker, or
Aurora Data API) now go through these factories. `CLOUD_PROVIDER=gcp`
swaps in the GCP adapters; anything else (default `aws`) keeps the
existing AWS behaviour bit-for-bit.
"""

from __future__ import annotations

import os
from functools import lru_cache
from typing import Any


def cloud_provider() -> str:
    return os.environ.get("CLOUD_PROVIDER", "aws").lower()


def _adapters():
    # The package is reachable at `database.src.cloud_adapters` inside the
    # Cloud Run image (PYTHONPATH=/app) and `backend.database.src.cloud_adapters`
    # when run from the repo root.
    try:
        from database.src import cloud_adapters
    except ImportError:
        from backend.database.src import cloud_adapters
    return cloud_adapters


def _data_api_client():
    try:
        from database.src.client import DataAPIClient
    except ImportError:
        from backend.database.src.client import DataAPIClient
    return DataAPIClient


@lru_cache(maxsize=1)
def get_db_client() -> Any:
    if cloud_provider() == "gcp":
        return _adapters().CloudSQLClient()
    return _data_api_client()()


@lru_cache(maxsize=1)
def get_queue():
    a = _adapters()
    return a.PubSubQueue() if cloud_provider() == "gcp" else a.SQSQueue()


@lru_cache(maxsize=1)
def get_vectors():
    a = _adapters()
    return a.PgVectorStore() if cloud_provider() == "gcp" else a.S3VectorsStore()


@lru_cache(maxsize=1)
def get_embeddings():
    a = _adapters()
    return a.OpenAIEmbeddings() if cloud_provider() == "gcp" else a.SageMakerEmbeddings()
