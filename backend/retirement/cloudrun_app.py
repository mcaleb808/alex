"""Cloud Run entry point for the Retirement service."""

import sys
from pathlib import Path

_BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

from common.cloudrun import make_http_app  # noqa: E402
from lambda_handler import lambda_handler  # noqa: E402

app = make_http_app(lambda_handler, service_name="retirement")
