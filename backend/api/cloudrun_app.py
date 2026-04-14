"""Cloud Run entry point for the API service.

`backend/api/main.py` already builds a FastAPI `app`. On Lambda it's wrapped
with Mangum; on Cloud Run we serve it directly with uvicorn — no adapter.
This tiny file just re-exports `app` so the Dockerfile's CMD is consistent
with the other services.
"""

import sys
from pathlib import Path

_BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

from main import app  # noqa: E402

# Cloud Run startup probe hits /healthz; the upstream FastAPI app doesn't
# define one. Add it here so the app stays portable to Lambda + Mangum.
@app.get("/healthz")
def _healthz():
    return {"status": "ok", "service": "api"}
