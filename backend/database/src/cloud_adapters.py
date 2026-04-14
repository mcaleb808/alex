"""Cloud-provider adapters for message queue, vector store, embeddings, and DB.

Each adapter class exposes the same small surface the Alex backend already uses.
The AWS classes wrap the pre-existing boto3 calls exactly as written; the GCP
classes are new. `backend.common.config` picks which one to return.

Why a shim at all? The migration from AWS to GCP touched four narrow seams in
the codebase (SQS, S3 Vectors, SageMaker, Aurora Data API). A shim lets the
AWS path stay bit-for-bit identical while the GCP path goes through new code,
so the course project remains runnable on AWS once KYC verification clears.
"""

from __future__ import annotations

import json
import logging
import os
import re
import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Message queue adapters
# ---------------------------------------------------------------------------

class SQSQueue:
    """AWS SQS publisher — wraps the existing boto3 send_message call."""

    def __init__(self) -> None:
        import boto3  # imported lazily so GCP environments don't need boto3

        self._client = boto3.client(
            "sqs",
            region_name=os.environ.get("DEFAULT_AWS_REGION", "us-east-1"),
        )
        self._queue_url = os.environ.get("SQS_QUEUE_URL", "")

    def send(self, payload: Dict[str, Any]) -> None:
        if not self._queue_url:
            logger.warning("SQS_QUEUE_URL not configured; message dropped")
            return
        self._client.send_message(
            QueueUrl=self._queue_url,
            MessageBody=json.dumps(payload),
        )


class PubSubQueue:
    """GCP Pub/Sub publisher."""

    def __init__(self) -> None:
        from google.cloud import pubsub_v1

        project_id = os.environ["GCP_PROJECT_ID"]
        topic = os.environ.get("PUBSUB_TOPIC", "analysis-jobs")
        self._publisher = pubsub_v1.PublisherClient()
        self._topic_path = self._publisher.topic_path(project_id, topic)

    def send(self, payload: Dict[str, Any]) -> None:
        data = json.dumps(payload).encode("utf-8")
        future = self._publisher.publish(self._topic_path, data=data)
        future.result(timeout=30)  # block until publish confirms


# ---------------------------------------------------------------------------
# Vector store adapters
# ---------------------------------------------------------------------------

class S3VectorsStore:
    """AWS S3 Vectors — mirrors the existing ingest_s3vectors.py + reporter code."""

    def __init__(self) -> None:
        import boto3

        self._client = boto3.client("s3vectors")
        self._bucket = os.environ["VECTOR_BUCKET"]
        self._index = os.environ.get("INDEX_NAME", "financial-research")

    def put(self, vector_id: str, embedding: List[float], metadata: Dict[str, Any]) -> None:
        self._client.put_vectors(
            vectorBucketName=self._bucket,
            indexName=self._index,
            vectors=[{
                "key": vector_id,
                "data": {"float32": embedding},
                "metadata": metadata,
            }],
        )

    def query(self, embedding: List[float], k: int = 5) -> List[Dict[str, Any]]:
        resp = self._client.query_vectors(
            vectorBucketName=self._bucket,
            indexName=self._index,
            queryVector={"float32": embedding},
            topK=k,
            returnMetadata=True,
        )
        return resp.get("vectors", [])


class PgVectorStore:
    """Postgres + pgvector store for the GCP deployment.

    Same semantics as S3VectorsStore.put/query; matches the dimensionality of
    whatever embedding service is configured (OpenAIEmbeddings → 1536).
    """

    def __init__(self) -> None:
        self._namespace = os.environ.get("VECTOR_NAMESPACE", "research")

    def _conn(self):
        # import locally so AWS path doesn't require psycopg
        import psycopg
        return psycopg.connect(_pg_dsn(), autocommit=True)

    def put(self, vector_id: str, embedding: List[float], metadata: Dict[str, Any]) -> None:
        with self._conn() as c, c.cursor() as cur:
            cur.execute(
                "INSERT INTO vectors (id, namespace, embedding, metadata) "
                "VALUES (%s, %s, %s, %s::jsonb) "
                "ON CONFLICT (namespace, id) DO UPDATE SET "
                "embedding = EXCLUDED.embedding, metadata = EXCLUDED.metadata",
                (vector_id, self._namespace, _pgvector_literal(embedding), json.dumps(metadata)),
            )

    def query(self, embedding: List[float], k: int = 5) -> List[Dict[str, Any]]:
        with self._conn() as c, c.cursor() as cur:
            cur.execute(
                "SELECT id, metadata, 1 - (embedding <=> %s) AS score "
                "FROM vectors WHERE namespace = %s "
                "ORDER BY embedding <=> %s LIMIT %s",
                (_pgvector_literal(embedding), self._namespace,
                 _pgvector_literal(embedding), k),
            )
            rows = cur.fetchall()
        return [
            {"key": r[0], "metadata": r[1], "score": float(r[2])}
            for r in rows
        ]


def _pgvector_literal(vec: List[float]) -> str:
    """pgvector accepts text of form '[1.0,2.0,...]'."""
    return "[" + ",".join(f"{x:.8f}" for x in vec) + "]"


# ---------------------------------------------------------------------------
# Embedding service adapters
# ---------------------------------------------------------------------------

class SageMakerEmbeddings:
    """AWS SageMaker embeddings — wraps the existing boto3 invoke_endpoint call."""

    def __init__(self) -> None:
        import boto3

        self._runtime = boto3.client("sagemaker-runtime")
        self._endpoint = os.environ["SAGEMAKER_ENDPOINT"]

    def embed(self, texts: List[str]) -> List[List[float]]:
        out: List[List[float]] = []
        for text in texts:
            resp = self._runtime.invoke_endpoint(
                EndpointName=self._endpoint,
                ContentType="application/json",
                Body=json.dumps({"inputs": text}),
            )
            result = json.loads(resp["Body"].read().decode())
            out.append(_flatten_hf_embedding(result))
        return out


class OpenAIEmbeddings:
    """OpenAI text-embedding-3-small — 1536 dims, drop-in for the GCP path."""

    def __init__(self) -> None:
        from openai import OpenAI

        self._client = OpenAI()  # reads OPENAI_API_KEY
        self._model = os.environ.get("OPENAI_EMBEDDING_MODEL", "text-embedding-3-small")

    def embed(self, texts: List[str]) -> List[List[float]]:
        resp = self._client.embeddings.create(model=self._model, input=texts)
        return [d.embedding for d in resp.data]


def _flatten_hf_embedding(result: Any) -> List[float]:
    """Unwrap the nested list the HuggingFace feature-extraction task returns."""
    if isinstance(result, list) and result:
        if isinstance(result[0], list) and result[0]:
            if isinstance(result[0][0], list):
                return result[0][0]
            return result[0]
    return result


# ---------------------------------------------------------------------------
# Relational DB adapter — Cloud SQL Postgres (replaces Aurora Data API on GCP)
# ---------------------------------------------------------------------------

class CloudSQLClient:
    """Drop-in replacement for DataAPIClient that talks to Cloud SQL Postgres.

    Matches the public surface of `backend.database.src.client.DataAPIClient`
    exactly: execute, query, query_one, insert, update, delete, and the three
    transaction methods. Parameter lists use the same `[{"name": x, "value": {...}}]`
    shape as the AWS Data API so `backend/database/src/models.py` does not need
    to change.
    """

    def __init__(self) -> None:
        self.database = os.environ.get("DB_NAME", "alex")

    # ------------------------------------------------------------------
    # Core
    # ------------------------------------------------------------------

    def execute(
        self,
        sql: str,
        parameters: Optional[List[Dict]] = None,
    ) -> Dict[str, Any]:
        translated_sql, args = _translate_sql(sql, parameters or [])

        import psycopg

        with psycopg.connect(_pg_dsn()) as conn:
            with conn.cursor() as cur:
                cur.execute(translated_sql, args)
                conn.commit()

                records: List[List[Dict]] = []
                column_metadata: List[Dict] = []
                if cur.description is not None:
                    column_metadata = [{"name": d.name} for d in cur.description]
                    try:
                        rows = cur.fetchall()
                    except psycopg.ProgrammingError:
                        rows = []
                    for row in rows:
                        records.append([_to_data_api_field(v) for v in row])

        return {
            "records": records,
            "columnMetadata": column_metadata,
            "numberOfRecordsUpdated": cur.rowcount if cur.rowcount != -1 else 0,
        }

    def query(
        self,
        sql: str,
        parameters: Optional[List[Dict]] = None,
    ) -> List[Dict[str, Any]]:
        response = self.execute(sql, parameters)
        if "records" not in response:
            return []

        columns = [c["name"] for c in response.get("columnMetadata", [])]
        out: List[Dict[str, Any]] = []
        for record in response["records"]:
            row: Dict[str, Any] = {}
            for i, col in enumerate(columns):
                row[col] = _from_data_api_field(record[i])
            out.append(row)
        return out

    def query_one(
        self,
        sql: str,
        parameters: Optional[List[Dict]] = None,
    ) -> Optional[Dict[str, Any]]:
        rows = self.query(sql, parameters)
        return rows[0] if rows else None

    # ------------------------------------------------------------------
    # CRUD sugar — identical signatures to DataAPIClient
    # ------------------------------------------------------------------

    def insert(
        self,
        table: str,
        data: Dict[str, Any],
        returning: Optional[str] = None,
    ) -> Optional[str]:
        columns = list(data.keys())
        placeholders = [_placeholder_for(data[c], c) for c in columns]
        sql = f"INSERT INTO {table} ({', '.join(columns)}) VALUES ({', '.join(placeholders)})"
        if returning:
            sql += f" RETURNING {returning}"

        params = self._build_parameters(data)
        response = self.execute(sql, params)
        if returning and response.get("records"):
            return _from_data_api_field(response["records"][0][0])
        return None

    def update(
        self,
        table: str,
        data: Dict[str, Any],
        where: str,
        where_params: Optional[Dict[str, Any]] = None,
    ) -> int:
        set_parts = [f"{col} = {_placeholder_for(val, col)}" for col, val in data.items()]
        sql = f"UPDATE {table} SET {', '.join(set_parts)} WHERE {where}"
        merged = {**data, **(where_params or {})}
        response = self.execute(sql, self._build_parameters(merged))
        return response.get("numberOfRecordsUpdated", 0)

    def delete(
        self,
        table: str,
        where: str,
        where_params: Optional[Dict[str, Any]] = None,
    ) -> int:
        sql = f"DELETE FROM {table} WHERE {where}"
        params = self._build_parameters(where_params) if where_params else None
        response = self.execute(sql, params)
        return response.get("numberOfRecordsUpdated", 0)

    # ------------------------------------------------------------------
    # Transactions — opaque string ids so callers don't change
    # ------------------------------------------------------------------

    def begin_transaction(self) -> str:
        # Postgres uses connection-scoped transactions; we simulate the AWS
        # token-based API by keeping a map of id → connection on the client.
        import psycopg

        conn = psycopg.connect(_pg_dsn())
        conn.autocommit = False
        tx_id = uuid.uuid4().hex
        _txn_store[tx_id] = conn
        return tx_id

    def commit_transaction(self, transaction_id: str) -> None:
        conn = _txn_store.pop(transaction_id, None)
        if conn is not None:
            conn.commit()
            conn.close()

    def rollback_transaction(self, transaction_id: str) -> None:
        conn = _txn_store.pop(transaction_id, None)
        if conn is not None:
            conn.rollback()
            conn.close()

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _build_parameters(data: Dict[str, Any]) -> List[Dict]:
        """Match DataAPIClient._build_parameters exactly."""
        if not data:
            return []
        out: List[Dict] = []
        for key, value in data.items():
            param: Dict[str, Any] = {"name": key}
            if value is None:
                param["value"] = {"isNull": True}
            elif isinstance(value, bool):
                param["value"] = {"booleanValue": value}
            elif isinstance(value, int):
                param["value"] = {"longValue": value}
            elif isinstance(value, float):
                param["value"] = {"doubleValue": value}
            elif isinstance(value, Decimal):
                param["value"] = {"stringValue": str(value)}
            elif isinstance(value, (date, datetime)):
                param["value"] = {"stringValue": value.isoformat()}
            elif isinstance(value, (dict, list)):
                param["value"] = {"stringValue": json.dumps(value)}
            else:
                param["value"] = {"stringValue": str(value)}
            out.append(param)
        return out


_txn_store: Dict[str, Any] = {}


# ---------------------------------------------------------------------------
# SQL / parameter translation (Data API :name → Postgres %s)
# ---------------------------------------------------------------------------

_PLACEHOLDER = re.compile(r":([A-Za-z_][A-Za-z0-9_]*)")


def _translate_sql(sql: str, parameters: List[Dict]) -> tuple[str, List[Any]]:
    """Translate `:name` placeholders to `%s` positional args for psycopg."""
    values_by_name: Dict[str, Any] = {
        p["name"]: _from_data_api_field(p["value"]) for p in parameters
    }
    positional: List[Any] = []

    def replace(match: "re.Match[str]") -> str:
        name = match.group(1)
        if name not in values_by_name:
            return match.group(0)
        positional.append(values_by_name[name])
        return "%s"

    return _PLACEHOLDER.sub(replace, sql), positional


def _placeholder_for(value: Any, _name: str) -> str:
    """Return the bound placeholder with any pg cast the old client would emit.

    DataAPIClient.insert/update append `::jsonb`, `::numeric`, `::date`,
    `::timestamp` casts on the Data API side. We reproduce those for psycopg.
    """
    if isinstance(value, (dict, list)):
        return f":{_name}::jsonb"
    if isinstance(value, Decimal):
        return f":{_name}::numeric"
    if isinstance(value, date) and not isinstance(value, datetime):
        return f":{_name}::date"
    if isinstance(value, datetime):
        return f":{_name}::timestamp"
    return f":{_name}"


def _to_data_api_field(value: Any) -> Dict[str, Any]:
    """Convert a Python value back into an AWS Data API 'field' dict."""
    if value is None:
        return {"isNull": True}
    if isinstance(value, bool):
        return {"booleanValue": value}
    if isinstance(value, int):
        return {"longValue": value}
    if isinstance(value, float):
        return {"doubleValue": value}
    if isinstance(value, Decimal):
        return {"stringValue": str(value)}
    if isinstance(value, (date, datetime)):
        return {"stringValue": value.isoformat()}
    if isinstance(value, (dict, list)):
        return {"stringValue": json.dumps(value)}
    if isinstance(value, (bytes, bytearray, memoryview)):
        return {"blobValue": bytes(value)}
    return {"stringValue": str(value)}


def _from_data_api_field(field: Dict[str, Any]) -> Any:
    if field.get("isNull"):
        return None
    if "booleanValue" in field:
        return field["booleanValue"]
    if "longValue" in field:
        return field["longValue"]
    if "doubleValue" in field:
        return field["doubleValue"]
    if "stringValue" in field:
        v = field["stringValue"]
        if v and v[0] in "{[":
            try:
                return json.loads(v)
            except json.JSONDecodeError:
                pass
        return v
    if "blobValue" in field:
        return field["blobValue"]
    return None


# ---------------------------------------------------------------------------
# Cloud SQL connection string
# ---------------------------------------------------------------------------

def _pg_dsn() -> str:
    """Build a psycopg DSN from env vars.

    Expected env vars on GCP:
      DB_HOST     — Cloud SQL private IP (e.g. 10.120.0.3)
      DB_NAME     — database name (default: alex)
      DB_USER     — user (default: alex_app)
      DB_PASSWORD — password from Secret Manager
      DB_SSLMODE  — optional, defaults to "require"
    """
    host = os.environ["DB_HOST"]
    db = os.environ.get("DB_NAME", "alex")
    user = os.environ.get("DB_USER", "alex_app")
    password = os.environ["DB_PASSWORD"]
    sslmode = os.environ.get("DB_SSLMODE", "require")
    return f"host={host} dbname={db} user={user} password={password} sslmode={sslmode}"
