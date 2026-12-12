from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import psycopg
from fastapi import APIRouter, Depends, FastAPI, Request, status
from fastapi.responses import JSONResponse
from psycopg_pool import PoolTimeout

from health_data_hub.api.auth import require_bearer_token, require_sync_token
from health_data_hub.api.database import (
    DatabaseUnavailableError,
    PoolProtocol,
    create_pool,
    create_sync_pool,
)
from health_data_hub.api.models import HealthResponse
from health_data_hub.api.post_commit_workout import PostCommitWorkoutProcessor, WeatherEnricher
from health_data_hub.api.routers import activity, imports, records, sync, workout_browser, workouts
from health_data_hub.api.running_analytics_webhook import RunningAnalyticsWebhook
from health_data_hub.api.settings import ApiSettings


def create_app(
    *,
    settings: ApiSettings | None = None,
    pool: PoolProtocol | None = None,
    sync_pool: PoolProtocol | None = None,
    running_webhook: RunningAnalyticsWebhook | None = None,
    weather_enricher: WeatherEnricher | None = None,
) -> FastAPI:
    """Create an API instance, with injectable configuration for tests."""

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        active_settings = settings or ApiSettings.from_env()
        application.state.settings = active_settings
        active_running_webhook = (
            running_webhook or RunningAnalyticsWebhook.from_settings(active_settings)
        )
        application.state.running_analytics_webhook = active_running_webhook
        application.state.post_commit_workout_processor = PostCommitWorkoutProcessor.from_settings(
            active_settings,
            running_webhook=active_running_webhook,
            weather_enricher=weather_enricher,
        )
        owns_pool = pool is None
        active_pool: Any = pool or create_pool(active_settings)
        application.state.db_pool = active_pool
        owns_sync_pool = sync_pool is None and active_settings.sync_database_url is not None
        active_sync_pool: Any = sync_pool
        if owns_sync_pool:
            active_sync_pool = create_sync_pool(active_settings)
        application.state.sync_db_pool = active_sync_pool
        if owns_pool:
            active_pool.open(wait=True)
        if owns_sync_pool:
            active_sync_pool.open(wait=True)
        try:
            yield
        finally:
            if owns_sync_pool:
                active_sync_pool.close()
            if owns_pool:
                active_pool.close()

    application = FastAPI(
        title="Health Data Hub API",
        version="0.1.0",
        description="Authenticated access to normalized Apple Health data and workout sync.",
        lifespan=lifespan,
    )

    @application.middleware("http")
    async def security_headers(request: Request, call_next: Any) -> Any:
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    @application.exception_handler(DatabaseUnavailableError)
    async def database_unavailable(
        _request: Request,
        _error: DatabaseUnavailableError,
    ) -> JSONResponse:
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content={"detail": "Database temporarily unavailable"},
            headers={"Retry-After": "5"},
        )

    @application.get("/health", response_model=HealthResponse, tags=["service"])
    def health(request: Request) -> HealthResponse:
        try:
            with (
                request.app.state.db_pool.connection() as connection,
                connection.cursor() as cursor,
            ):
                cursor.execute("SELECT 1 AS database_ok")
                row = cursor.fetchone()
        except (psycopg.Error, PoolTimeout) as error:
            raise DatabaseUnavailableError("Database temporarily unavailable") from error
        if not row or row.get("database_ok") != 1:
            raise DatabaseUnavailableError("Database health check failed")
        return HealthResponse(status="ok", database="ok")

    versioned_router = APIRouter(
        prefix="/v1",
        dependencies=[Depends(require_bearer_token)],
    )
    versioned_router.include_router(imports.router)
    versioned_router.include_router(records.router)
    versioned_router.include_router(workouts.router)
    # Keep /workouts/running ahead of the dynamic /workouts/{workout_id} route.
    versioned_router.include_router(workout_browser.router)
    versioned_router.include_router(activity.router)
    application.include_router(versioned_router)

    sync_router = APIRouter(
        prefix="/v1/sync",
        dependencies=[Depends(require_sync_token)],
    )
    sync_router.include_router(sync.router)
    application.include_router(sync_router)
    return application


app = create_app()

__all__ = ["app", "create_app"]
