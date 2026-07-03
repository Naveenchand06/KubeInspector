"""FastAPI application entry point for KubeInspector.

Loads environment variables from .env BEFORE any other imports so that
GOOGLE_API_KEY is available in os.environ when ADK initializes.
Serves the frontend at / and exposes the /api/investigate endpoint.
"""

import logging
from pathlib import Path

from dotenv import load_dotenv

# Load .env into os.environ before ADK / agent imports
load_dotenv()

from app.core.config import get_log_level  # noqa: E402

# Configure root logger
logging.basicConfig(
    level=get_log_level(),
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)

from fastapi import FastAPI  # noqa: E402
from fastapi.responses import FileResponse  # noqa: E402
from fastapi.staticfiles import StaticFiles  # noqa: E402

from app.api.routes import router as api_router  # noqa: E402

STATIC_DIR = Path(__file__).resolve().parent.parent / "static"

app = FastAPI(
    title="KubeInspector",
    description="Kubernetes troubleshooting agent powered by Google ADK 2.0",
    version="0.1.0",
)

app.include_router(api_router)

app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.get("/")
async def serve_frontend() -> FileResponse:
    """Serve the frontend single-page application."""
    return FileResponse(str(STATIC_DIR / "index.html"))
