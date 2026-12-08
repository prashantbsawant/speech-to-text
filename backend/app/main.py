"""Application entry point: `uvicorn app.main:app`."""

from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from starlette.responses import Response

from .config import Settings, get_settings
from .db import Database
from .records.router import router as records_router
from .security import ClientIdentityMiddleware, RateLimiter
from .transcription.engines import TranscriptionEngine, create_engine
from .transcription.router import router as stt_router
from .transcription.service import TranscriptionService

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("app")


def create_app(settings: Settings | None = None, engine: TranscriptionEngine | None = None) -> FastAPI:
    settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.db = Database(settings.database_path)
        eng = engine or create_engine(settings)
        app.state.stt = TranscriptionService(settings, eng)
        app.state.stt_limiter = RateLimiter(settings.stt_rate_limit_per_minute)
        await app.state.stt.start()
        # Load the model in the background so the rest of the app is usable immediately.
        loader = asyncio.create_task(eng.load())
        loader.add_done_callback(
            lambda t: t.cancelled() or not t.exception() or log.error("Engine failed to load: %r", t.exception())
        )
        app.state.stt_loader = loader
        yield
        loader.cancel()
        await app.state.stt.stop()
        await eng.close()
        app.state.db.close()

    app = FastAPI(title="Workspace with Speech-to-Text", lifespan=lifespan)
    app.state.settings = settings
    app.add_middleware(ClientIdentityMiddleware)
    if settings.cors_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=settings.cors_origins,
            allow_credentials=True,
            allow_methods=["GET", "POST", "PUT", "DELETE"],
            allow_headers=["Content-Type", "X-Requested-With"],
        )

    max_body = int(settings.stt_max_upload_mb * 1024 * 1024) + 64 * 1024

    @app.middleware("http")
    async def upload_size_guard(request: Request, call_next):
        # Reject oversize uploads before reading the body.
        if request.url.path == "/api/transcription/process":
            length = request.headers.get("content-length")
            if length is None:
                return JSONResponse({"detail": {"code": "length_required", "message": "Content-Length required."}},
                                    status_code=411)  # fmt: skip
            if not length.isdigit() or int(length) > max_body:
                return JSONResponse(
                    {"detail": {"code": "too_large",
                                "message": f"The recording exceeds the {settings.stt_max_upload_mb:g} MB limit."}},
                    status_code=413,
                )  # fmt: skip
        return await call_next(request)

    app.include_router(stt_router)
    app.include_router(records_router)

    @app.get("/api/health")
    async def health(request: Request):
        stt = await request.app.state.stt.engine.health()
        loader = request.app.state.stt_loader
        if loader.done() and not loader.cancelled() and loader.exception():
            stt["ready"] = False
            stt["error"] = "model failed to load"
        return {"status": "ok", "stt": stt, "queue_depth": request.app.state.stt.queue.qsize()}

    @app.get("/api/metrics")
    async def metrics():
        return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)

    # Serve the built frontend from the same origin (no CORS, cookies stay first-party).
    dist = settings.frontend_dist
    if dist.is_dir():
        app.mount("/assets", StaticFiles(directory=dist / "assets"), name="assets")

        @app.get("/{path:path}", include_in_schema=False)
        async def spa(path: str):
            if path.startswith("api/"):
                return JSONResponse({"detail": "Not Found"}, status_code=404)
            candidate = (dist / path).resolve()
            if path and candidate.is_file() and dist.resolve() in candidate.parents:
                return FileResponse(candidate)
            return FileResponse(dist / "index.html")

    return app


app = create_app()
