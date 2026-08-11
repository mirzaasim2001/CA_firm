from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from . import db
from .ai import llm, ocr
from .config import settings
from .routers import auth, clients, filings, registers, tools


@asynccontextmanager
async def lifespan(app: FastAPI):
    await db.connect()
    await db.apply_schema()
    yield
    await db.disconnect()


app = FastAPI(
    title="CA Workbench API",
    description=(
        "Practice tooling for an individual Chartered Accountant: statutory "
        "compliance calendar, bank-statement parsing, GST reconciliation, and a "
        "knowledge assistant.\n\n"
        "All product logic lives here. The web frontend is a replaceable client."
    ),
    version="0.1.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    # Local Next.js dev server. Tighten to the real origin before deploying.
    allow_origins=["http://localhost:3000", "http://127.0.0.1:3000"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth.router)
app.include_router(clients.router)
app.include_router(filings.router)
app.include_router(tools.router)
app.include_router(registers.router)


@app.get("/health", tags=["meta"])
async def health() -> dict:
    try:
        await db.fetchval("SELECT 1")
        database = "up"
    except Exception as exc:  # surfaced, not swallowed - this is the health check
        database = f"down: {exc}"

    ocr_ok, ocr_reason = ocr.available()
    return {
        # The API is usable without a model or OCR, so neither degrades status.
        "status": "ok" if database == "up" else "degraded",
        "database": database,
        "llm": await llm.health(),
        "ocr": {"available": ocr_ok, "reason": ocr_reason},
        "environment": settings.app_env,
    }
