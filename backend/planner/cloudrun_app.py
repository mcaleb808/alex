"""Cloud Run entry point for the Planner service.

Keeps `lambda_handler.py` untouched — imports the existing `run_orchestrator`
coroutine and serves it behind a Pub/Sub push endpoint.
"""

import sys
from pathlib import Path

# Ensure the backend/ root is importable when this file runs as a script
# from within the Docker image (WORKDIR=/app, backend/common is /app/common).
_BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

from common.cloudrun import make_pubsub_app  # noqa: E402
from lambda_handler import run_orchestrator  # noqa: E402

app = make_pubsub_app(run_orchestrator, service_name="planner")
