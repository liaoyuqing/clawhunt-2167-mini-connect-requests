"""应用装配。"""
from __future__ import annotations

from collections.abc import Callable
from datetime import datetime

from fastapi import FastAPI
from sqlalchemy.engine import Engine

from .api.routes import router
from .config import Settings, load_settings
from .db import build_engine, build_session_factory
from .errors import install_error_handlers
from .models import utcnow
from .schemas import HealthOut
from .services.leads import LeadClient, RecordingStubLeadClient
from .services.text_guard import ContentSafety, KeywordContentSafety


def create_app(
    settings: Settings | None = None,
    *,
    engine: Engine | None = None,
    lead_client: LeadClient | None = None,
    safety_client: ContentSafety | None = None,
    clock: Callable[[], datetime] | None = None,
) -> FastAPI:
    """组装应用；外部依赖（线索客户端、时钟、引擎）均可注入，便于测试。"""
    resolved_settings = settings or load_settings()
    resolved_engine = engine or build_engine(resolved_settings.database_url)
    app = FastAPI(
        title="会员空间平台 · 会员端对接意向接口",
        version="1.0.0",
        description="会员小程序对接意向：提交、我的对接列表与撤回。",
    )
    app.state.settings = resolved_settings
    app.state.engine = resolved_engine
    app.state.session_factory = build_session_factory(resolved_engine)
    app.state.lead_client = lead_client or RecordingStubLeadClient()
    app.state.safety = safety_client or KeywordContentSafety(resolved_settings.content_blocklist)
    app.state.clock = clock or utcnow
    install_error_handlers(app)
    app.include_router(router)

    @app.get("/healthz", response_model=HealthOut, tags=["ops"])
    def healthz() -> HealthOut:
        return HealthOut(status="ok")

    return app

