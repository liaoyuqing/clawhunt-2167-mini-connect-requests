"""ASGI 入口：uvicorn app.asgi:app。"""
from __future__ import annotations

from .main import create_app

app = create_app()

