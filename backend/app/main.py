import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text

from . import ws
from .config import get_settings
from .db import engine, init_db
from .routers import transcriptions
from .services.stt import model_holder

settings = get_settings()
logging.basicConfig(level=settings.log_level, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("app")


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    load_task = None
    if settings.stt_enabled:
        # Load the model in the background so the API (and /health) is up immediately.
        load_task = asyncio.create_task(model_holder.load(settings))
    yield
    if load_task and not load_task.done():
        load_task.cancel()


app = FastAPI(title="Speech to Text API", version="1.0.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.include_router(transcriptions.router)
app.include_router(ws.router)


@app.get("/health", tags=["health"])
def health():
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        db_status = "ok"
    except Exception as exc:
        log.warning("DB health check failed: %s", exc)
        db_status = "error"
    return {
        "status": "ok" if db_status == "ok" else "degraded",
        "database": db_status,
        "model": settings.whisper_model,
        "model_status": model_holder.status,
        "model_error": model_holder.error,
    }
