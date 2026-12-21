"""FastAPI application factory."""

from fastapi import FastAPI

from app.api import admin, approvals, auth, chat, health
from app.core.config import get_settings
from app.core.errors import install_error_handlers
from app.core.logging import configure_logging
from app.modules import register_all, routers
from app.observability.middleware import RequestContextMiddleware


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging(settings.log_level)
    app = FastAPI(title="DeptPilot API", version="0.1.0")
    app.add_middleware(RequestContextMiddleware)
    install_error_handlers(app)
    app.include_router(health.router)
    app.include_router(auth.router)
    app.include_router(admin.router)
    app.include_router(chat.router)
    app.include_router(approvals.router)
    for router in routers():
        app.include_router(router)  # type: ignore[arg-type]
    register_all()
    return app


app = create_app()
