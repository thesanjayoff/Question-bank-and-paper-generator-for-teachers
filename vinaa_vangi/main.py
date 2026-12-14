"""FastAPI application entrypoint for Vinaa Vangi."""

from __future__ import annotations

import json
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from vinaa_vangi.api.routes_analysis import router as analysis_router
from vinaa_vangi.api.routes_blueprints import router as blueprints_router
from vinaa_vangi.api.routes_eval import router as eval_router
from vinaa_vangi.api.routes_io import router as io_router
from vinaa_vangi.api.routes_papers import router as papers_router
from vinaa_vangi.api.routes_questions import router as questions_router
from vinaa_vangi.api.routes_security import router as security_router
from vinaa_vangi.config import APP_NAME, APP_NAME_TA, BASE_DIR, settings
from vinaa_vangi.database import init_db
from vinaa_vangi.services.blueprint_store import seed_starter_blueprints_if_empty
from vinaa_vangi.services.security import seed_demo_users_if_empty
from vinaa_vangi.services.seed_data import seed_demo_bank_if_empty

TEMPLATES_DIR = BASE_DIR / "app" / "templates"
STATIC_DIR = BASE_DIR / "app" / "static"
I18N_DIR = BASE_DIR / "vinaa_vangi" / "i18n"


def load_i18n(lang: str) -> dict[str, Any]:
    code = "ta" if lang == "ta" else "en"
    path = I18N_DIR / f"{code}.json"
    return json.loads(path.read_text(encoding="utf-8"))


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    seed_demo_users_if_empty()
    seed_demo_bank_if_empty()
    seed_starter_blueprints_if_empty()
    yield


app = FastAPI(title=APP_NAME, lifespan=lifespan)

app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
app.include_router(questions_router)
app.include_router(papers_router)
app.include_router(blueprints_router)
app.include_router(io_router)
app.include_router(security_router)
app.include_router(analysis_router)
app.include_router(eval_router)


@app.middleware("http")
async def add_security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "SAMEORIGIN"
    response.headers["Referrer-Policy"] = "no-referrer"
    return response


@app.get("/", response_class=HTMLResponse)
def index() -> HTMLResponse:
    html = (TEMPLATES_DIR / "index.html").read_text(encoding="utf-8")
    html = html.replace("{{APP_NAME}}", APP_NAME).replace("{{APP_NAME_TA}}", APP_NAME_TA)
    return HTMLResponse(content=html)


@app.get("/manifest.webmanifest")
def manifest() -> FileResponse:
    return FileResponse(
        STATIC_DIR / "manifest.webmanifest",
        media_type="application/manifest+json",
    )


@app.get("/sw.js")
def service_worker() -> FileResponse:
    return FileResponse(
        STATIC_DIR / "sw.js",
        media_type="application/javascript",
    )


@app.get("/api/config")
def api_config() -> JSONResponse:
    return JSONResponse(
        {
            "app_name": APP_NAME,
            "app_name_ta": APP_NAME_TA,
            "mode": settings.mode,
            "air_gapped": settings.air_gapped,
            "ai_enabled": settings.ai_enabled,
            "require_second_reviewer_for_papers": settings.require_second_reviewer_for_papers,
            "retention_days_student_marks": settings.retention_days_student_marks,
        }
    )


@app.get("/api/i18n/{lang}")
def api_i18n(lang: str) -> JSONResponse:
    return JSONResponse(load_i18n(lang))


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "app": APP_NAME}
