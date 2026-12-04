"""ASGI entry point: `uvicorn neurahack.api.main:app`."""
from .app import create_app

app = create_app()
