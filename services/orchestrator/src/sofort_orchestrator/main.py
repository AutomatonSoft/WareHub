from __future__ import annotations

import asyncio
import logging
import time
import uuid
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from .api.marketplace_job_routes import MarketplaceJobDeps
from .api.product_editor_routes import ProductEditorDeps
from .api.routes import Deps, router
from .api.product_review_routes import router as product_review_router
from .application.marketplace_job_service import MarketplaceJobService
from .application.marketplace_job_worker import run_marketplace_job_worker
from .application.product_editor_service import ProductEditorService
from .application.product_editor_job_worker import run_product_editor_job_worker
from .application.job_worker import run_job_worker
from .application.reconciliation_scheduler import run_reconciliation_scheduler
from .application.otto_category_scheduler import run_otto_category_scheduler
from .application.otto_publication_scheduler import run_otto_publication_scheduler
from .application.kaufland_publication_scheduler import run_kaufland_publication_scheduler
from .application.orchestrator_service import OrchestratorService
from .application.temuflow_service import TemuflowService
from .domain.models import ErrorContract
from .infra.channel_limiter import InMemoryChannelLimiter
from .infra.circuit_breaker import InMemoryCircuitBreaker
from .infra.ean_pool_gateway import EanPoolGateway
from .infra.marketplace_ean_mapping_gateway import MarketplaceEanMappingGateway
from .infra.http_client import HttpClient
from .infra.idempotency import SqliteIdempotencyStore
from .infra.job_store import SqliteJobStore
from .infra.marketplace_adapters import MarketplaceAdapters
from .infra.marketplace_job_gateway import MarketplaceJobGateway
from .infra.marketplace_job_store import SqliteMarketplaceJobStore
from .infra.metrics import InMemoryMetrics
from .infra.product_editor_gateway import ProductEditorGateway
from .infra.product_editor_store import SqliteProductEditorStore
from .openapi_schema import install_custom_openapi
from .infra.settings import settings
from .infra.temuflow_client import TemuflowClient
from .observability import capture_exception, configure_observability, reset_request_id, set_request_id

logger = logging.getLogger("sofort_orchestrator")
configure_observability(service_name=settings.service_name, log_level=settings.log_level)
_shared_http_client: HttpClient | None = None
_ORCHESTRATOR_SERVICE_ROOT = Path(__file__).resolve().parents[2]


def _ensure_sqlite_parent_dir(db_path: str) -> str:
    path = Path(db_path)
    if not path.is_absolute():
        path = _ORCHESTRATOR_SERVICE_ROOT / path
    if path.parent != Path():
        path.parent.mkdir(parents=True, exist_ok=True)
    return str(path)


def _build_http_client() -> HttpClient:
    global _shared_http_client
    if _shared_http_client is None:
        _shared_http_client = HttpClient(timeout_seconds=settings.timeout_seconds, retries=settings.retries)
    return _shared_http_client


def _build_service() -> OrchestratorService:
    http_client = _build_http_client()
    adapters = MarketplaceAdapters(
        base_url=settings.base_url,
        http_client=http_client,
        service_auth_token=settings.service_auth_token,
        kaufland_publish_timeout_seconds=settings.kaufland_publish_timeout_seconds,
        hood_timeout_seconds=settings.hood_timeout_seconds,
    )
    circuit_breaker = InMemoryCircuitBreaker(
        failure_threshold=settings.circuit_breaker_failure_threshold,
        open_seconds=settings.circuit_breaker_open_seconds,
        enabled=settings.enable_circuit_breaker,
    )
    channel_limiter = InMemoryChannelLimiter(
        max_inflight_per_key=settings.channel_limiter_max_inflight_per_key,
        enabled=settings.enable_channel_limiter,
    )
    ean_pool_gateway = EanPoolGateway(
        base_url=settings.base_url,
        http_client=http_client,
        service_auth_token=settings.service_auth_token,
    )
    marketplace_ean_mapping_gateway = MarketplaceEanMappingGateway(
        base_url=settings.base_url,
        http_client=http_client,
        service_auth_token=settings.service_auth_token,
    )
    temuflow = None
    if settings.temuflow_mock_enabled:
        temuflow = TemuflowService(
            client=TemuflowClient(
                http_client, origin=settings.temuflow_mock_origin,
                api_key=settings.temuflow_mock_key, timeout=settings.temuflow_timeout,
            ),
            http=http_client, database_url=settings.base_url,
            database_token=settings.service_auth_token, namespace=settings.temuflow_namespace,
        )
    return OrchestratorService(
        adapters=adapters,
        circuit_breaker=circuit_breaker,
        channel_limiter=channel_limiter,
        ean_pool_gateway=ean_pool_gateway,
        marketplace_ean_mapping_gateway=marketplace_ean_mapping_gateway,
        temuflow=temuflow,
    )


def _build_marketplace_job_store() -> SqliteMarketplaceJobStore:
    store_path = settings.jobs_sqlite_path.replace(".sqlite3", "_marketplace.sqlite3")
    return SqliteMarketplaceJobStore(db_path=_ensure_sqlite_parent_dir(store_path))


def _build_marketplace_job_service() -> MarketplaceJobService:
    http_client = _build_http_client()
    gateway = MarketplaceJobGateway(
        base_url=settings.base_url,
        http_client=http_client,
        service_auth_token=settings.service_auth_token,
        timeout_seconds=settings.marketplace_toggle_timeout_seconds,
    )
    return MarketplaceJobService(gateway=gateway)


def _build_idempotency_store() -> SqliteIdempotencyStore:
    return SqliteIdempotencyStore(
        db_path=_ensure_sqlite_parent_dir(settings.idempotency_sqlite_path),
        ttl_seconds=settings.idempotency_ttl_seconds,
    )


def _build_job_store() -> SqliteJobStore:
    return SqliteJobStore(db_path=_ensure_sqlite_parent_dir(settings.jobs_sqlite_path))


def _build_metrics() -> InMemoryMetrics:
    return InMemoryMetrics()


def _build_product_editor_service(*, job_store: SqliteJobStore) -> ProductEditorService:
    http_client = _build_http_client()
    gateway = ProductEditorGateway(
        base_url=settings.base_url,
        http_client=http_client,
        service_auth_token=settings.service_auth_token,
        discover_timeout_seconds=settings.discover_timeout_seconds,
    )
    store_path = settings.jobs_sqlite_path.replace(".sqlite3", "_product_editor.sqlite3")
    store = SqliteProductEditorStore(db_path=_ensure_sqlite_parent_dir(store_path))
    return ProductEditorService(
        gateway=gateway,
        store=store,
        orchestrator_job_store=job_store,
    )


def configure_runtime_dependencies() -> None:
    if Deps.service is None:
        Deps.service = _build_service()
    if Deps.idempotency_store is None:
        Deps.idempotency_store = _build_idempotency_store()
    if Deps.job_store is None:
        Deps.job_store = _build_job_store()
    if Deps.metrics is None:
        Deps.metrics = _build_metrics()
    if MarketplaceJobDeps.store is None:
        MarketplaceJobDeps.store = _build_marketplace_job_store()
    if MarketplaceJobDeps.service is None:
        MarketplaceJobDeps.service = _build_marketplace_job_service()
    if ProductEditorDeps.service is None:
        ProductEditorDeps.service = _build_product_editor_service(job_store=Deps.job_store)


def close_runtime_dependencies() -> None:
    global _shared_http_client

    if _shared_http_client is not None:
        _shared_http_client.close()
        _shared_http_client = None

    Deps.service = None
    MarketplaceJobDeps.service = None
    MarketplaceJobDeps.store = None
    ProductEditorDeps.service = None


async def _run_background_worker(worker_name: str, worker_coro):
    logger.info("background_worker_started", extra={"worker": worker_name})
    try:
        await worker_coro
    except asyncio.CancelledError:
        logger.info("background_worker_cancelled", extra={"worker": worker_name})
        raise
    except Exception as exc:  # noqa: BLE001
        logger.exception("background_worker_crashed", extra={"worker": worker_name})
        capture_exception(exc)
        raise


@asynccontextmanager
async def lifespan(_app: FastAPI):
    job_worker_task: asyncio.Task | None = None
    marketplace_job_worker_task: asyncio.Task | None = None
    product_editor_job_worker_task: asyncio.Task | None = None
    reconciliation_scheduler_task: asyncio.Task | None = None
    otto_category_scheduler_task: asyncio.Task | None = None
    otto_publication_scheduler_task: asyncio.Task | None = None
    kaufland_publication_scheduler_task: asyncio.Task | None = None
    configure_runtime_dependencies()
    record_only_worker_task: asyncio.Task | None = None
    if settings.app_env == "stage" and settings.temuflow_record_only_worker_enabled:
        from .api.temuflow_pending_routes import allocated_inventory, _open_existing_store, _read_configured_policy
        from .application.temuflow_record_only_worker import run_record_only_worker

        record_only_worker_task = asyncio.create_task(run_record_only_worker(
            read_policy=lambda: _read_configured_policy(allow_disabled=True),
            open_store=_open_existing_store, read_inventory=allocated_inventory,
        ))
    if settings.enable_job_worker:
        service = Deps.service
        job_store = Deps.job_store
        if service is None or job_store is None:
            raise RuntimeError("Worker dependencies are not configured")
        job_worker_task = asyncio.create_task(
            _run_background_worker(
                "job_worker",
                run_job_worker(
                    service=service,
                    job_store=job_store,
                    poll_interval_seconds=settings.job_worker_poll_interval_seconds,
                ),
            )
        )
        marketplace_service = MarketplaceJobDeps.service
        marketplace_store = MarketplaceJobDeps.store
        if marketplace_service is None or marketplace_store is None:
            raise RuntimeError("Marketplace worker dependencies are not configured")
        marketplace_job_worker_task = asyncio.create_task(
            _run_background_worker(
                "marketplace_job_worker",
                run_marketplace_job_worker(
                    service=marketplace_service,
                    job_store=marketplace_store,
                    poll_interval_seconds=settings.job_worker_poll_interval_seconds,
                ),
            )
        )
        product_editor_service = ProductEditorDeps.service
        if product_editor_service is None:
            raise RuntimeError("Product Editor worker dependencies are not configured")
        product_editor_job_worker_task = asyncio.create_task(
            _run_background_worker(
                "product_editor_job_worker",
                run_product_editor_job_worker(
                    service=product_editor_service,
                    job_store=product_editor_service.store,
                    poll_interval_seconds=settings.job_worker_poll_interval_seconds,
                ),
            )
        )
    if settings.enable_reconciliation_scheduler:
        job_store = Deps.job_store
        if job_store is None:
            raise RuntimeError("Reconciliation scheduler dependencies are not configured")
        reconciliation_scheduler_task = asyncio.create_task(
            _run_background_worker(
                "reconciliation_scheduler",
                run_reconciliation_scheduler(
                    job_store=job_store,
                    poll_interval_seconds=settings.reconciliation_scheduler_poll_interval_seconds,
                    reports_ttl_seconds=settings.reconciliation_reports_ttl_seconds,
                    reports_max_per_ean=settings.reconciliation_reports_max_per_ean,
                ),
            )
        )
    if settings.enable_otto_category_scheduler:
        if not settings.service_auth_token:
            raise RuntimeError("OTTO category scheduler requires ORCHESTRATOR_SERVICE_AUTH_TOKEN")
        otto_category_scheduler_task = asyncio.create_task(
            _run_background_worker(
                "otto_category_scheduler",
                run_otto_category_scheduler(
                    base_url=settings.base_url,
                    token=settings.service_auth_token,
                    poll_interval_seconds=settings.otto_category_scheduler_poll_interval_seconds,
                ),
            )
        )
    if settings.enable_job_worker and settings.service_auth_token:
        kaufland_publication_scheduler_task = asyncio.create_task(
            _run_background_worker("kaufland_publication_scheduler", run_kaufland_publication_scheduler(
                base_url=settings.base_url, token=settings.service_auth_token,
            ))
        )
        otto_publication_scheduler_task = asyncio.create_task(
            _run_background_worker("otto_publication_scheduler", run_otto_publication_scheduler(
                base_url=settings.base_url, token=settings.service_auth_token,
            ))
        )
    try:
        yield
    finally:
        if record_only_worker_task is not None:
            record_only_worker_task.cancel()
            try:
                await record_only_worker_task
            except asyncio.CancelledError:
                pass
        if kaufland_publication_scheduler_task is not None:
            kaufland_publication_scheduler_task.cancel()
            try:
                await kaufland_publication_scheduler_task
            except asyncio.CancelledError:
                pass
        if otto_publication_scheduler_task is not None:
            otto_publication_scheduler_task.cancel()
            try:
                await otto_publication_scheduler_task
            except asyncio.CancelledError:
                pass
        if job_worker_task is not None:
            job_worker_task.cancel()
            try:
                await job_worker_task
            except asyncio.CancelledError:
                pass
        if marketplace_job_worker_task is not None:
            marketplace_job_worker_task.cancel()
            try:
                await marketplace_job_worker_task
            except asyncio.CancelledError:
                pass
        if product_editor_job_worker_task is not None:
            product_editor_job_worker_task.cancel()
            try:
                await product_editor_job_worker_task
            except asyncio.CancelledError:
                pass
        if reconciliation_scheduler_task is not None:
            reconciliation_scheduler_task.cancel()
            try:
                await reconciliation_scheduler_task
            except asyncio.CancelledError:
                pass
        if otto_category_scheduler_task is not None:
            otto_category_scheduler_task.cancel()
            try:
                await otto_category_scheduler_task
            except asyncio.CancelledError:
                pass
        close_runtime_dependencies()


app = FastAPI(
    title="sb-sofort-orchestrator-service",
    version="1.0.0",
    lifespan=lifespan,
    openapi_url="/api/v1/openapi.json",
    docs_url=None,
    redoc_url=None,
)
install_custom_openapi(app)


@app.middleware("http")
async def request_logging_middleware(request: Request, call_next):
    configure_runtime_dependencies()
    request_id = request.headers.get("X-Request-Id") or str(uuid.uuid4())
    request.state.request_id = request_id
    started = time.perf_counter()
    token = set_request_id(request_id)

    try:
        response = await call_next(request)
    except Exception as exc:  # noqa: BLE001
        latency_ms = round((time.perf_counter() - started) * 1000, 2)
        logger.exception(
            "request_failed",
            extra={"route": request.url.path, "status": 500, "latency_ms": latency_ms},
        )
        capture_exception(exc)
        reset_request_id(token)
        raise

    latency_ms = round((time.perf_counter() - started) * 1000, 2)
    logger.info(
        "request_finished",
        extra={"route": request.url.path, "status": response.status_code, "latency_ms": latency_ms},
    )
    if Deps.metrics is not None:
        Deps.metrics.record_request(status_code=response.status_code, latency_ms=latency_ms)
    response.headers["X-Request-Id"] = request_id
    reset_request_id(token)
    return response


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError):
    request_id = getattr(request.state, "request_id", request.headers.get("X-Request-Id") or str(uuid.uuid4()))
    errors = exc.errors()
    for error in errors:
        context = error.get("ctx")
        if isinstance(context, dict) and isinstance(context.get("error"), Exception):
            # Pydantic attaches the validator exception itself to the context.
            error["ctx"] = {**context, "error": str(context["error"])}
    payload = ErrorContract(
        code="orchestrator_request_validation_failed",
        message="Request body validation failed",
        request_id=request_id,
        details={"errors": errors},
    ).model_dump()
    return JSONResponse(status_code=422, content=payload, headers={"X-Request-Id": request_id})


app.include_router(router)
app.include_router(product_review_router)
