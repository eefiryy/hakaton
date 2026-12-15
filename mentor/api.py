"""FastAPI-приложение: API и веб-интерфейс ИИ-наставника."""

from __future__ import annotations

import logging
import re
import threading
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool
from .personal import router as personal_router, get_student_context

from .config import BASE_DIR, get_settings
from .rag import RAGService
from .sample_data import demo_files, ensure_sample_documents

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger(__name__)

app = FastAPI(
    title="ИИ-наставник УрФУ",
    description="RAG-сервис по учебным планам и рабочим программам",
    version="1.0.0",
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(personal_router)
_service: RAGService | None = None
_service_lock = threading.Lock()

WEB_DIR = BASE_DIR / "web"
WEB_DIR.mkdir(exist_ok=True)
app.mount("/static", StaticFiles(directory=str(WEB_DIR)), name="static")


def get_service() -> RAGService:
    global _service
    if _service is None:
        with _service_lock:
            if _service is None:
                _service = RAGService(get_settings())
    return _service


class AskRequest(BaseModel):
    question: str = Field(..., min_length=1, max_length=2000)
    discipline: Optional[str] = Field(None, max_length=300)
    k: Optional[int] = Field(None, ge=1, le=20)
    user_id: Optional[int] = Field(None, ge=1)


class PlanRequest(BaseModel):
    days: int = Field(7, ge=1, le=30)
    discipline: Optional[str] = Field(None, max_length=300)


class QuizRequest(BaseModel):
    topic: str = Field("", max_length=500)
    count: int = Field(5, ge=3, le=10)
    discipline: Optional[str] = Field(None, max_length=300)


class IngestResponse(BaseModel):
    ok: bool
    report: dict
    stats: dict


def _safe_name(name: str) -> str:
    name = Path(name or "document").name
    name = re.sub(r"[^\w.\- ()]+", "_", name, flags=re.UNICODE)
    return name[:120] or "document"


@app.get("/", include_in_schema=False)
def index() -> FileResponse:
    # no-cache: браузер перепроверяет index.html и не держит старую разметку
    # вместе с новым app.js.
    return FileResponse(
        WEB_DIR / "index.html",
        headers={"Cache-Control": "no-cache"},
    )


@app.get("/api/health")
def health() -> dict:
    try:
        service = get_service()
        data = service.stats()
        return {"status": "ok", **data}
    except Exception as exc:
        logger.exception("health check failed")
        return {"status": "error", "error": str(exc), "ready": False}


@app.get("/api/stats")
def stats() -> dict:
    try:
        return get_service().stats()
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.get("/api/disciplines")
def disciplines() -> dict:
    try:
        return {"items": get_service().disciplines()}
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.get("/api/documents")
def documents() -> dict:
    try:
        return {"items": get_service().documents()}
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.post("/api/ask")
def ask(request: AskRequest) -> dict:
    try:
        student_context = None

        if request.user_id is not None:
            student_context = get_student_context(request.user_id)

            if student_context is None:
                raise HTTPException(
                    status_code=404,
                    detail="Пользователь не найден"
                )

        answer = get_service().ask(
            question=request.question,
            k=request.k,
            discipline=request.discipline,
            student_context=student_context,
        )
        return answer.to_dict()

    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("ask failed")
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.post("/api/plan")
def plan(request: PlanRequest) -> dict:
    try:
        return get_service().plan(days=request.days, discipline=request.discipline).to_dict()
    except Exception as exc:
        logger.exception("plan failed")
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.post("/api/quiz")
def quiz(request: QuizRequest) -> dict:
    try:
        return get_service().quiz(
            topic=request.topic, count=request.count, discipline=request.discipline
        ).to_dict()
    except Exception as exc:
        logger.exception("quiz failed")
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.post("/api/ingest", response_model=IngestResponse)
async def ingest(files: list[UploadFile] = File(...)) -> IngestResponse:
    settings = get_settings()
    upload_dir = settings.raw_dir / "uploads"
    upload_dir.mkdir(parents=True, exist_ok=True)
    saved: list[Path] = []
    for upload in files:
        suffix = Path(upload.filename or "").suffix.lower()
        if suffix not in {".pdf", ".docx", ".txt", ".md"}:
            raise HTTPException(
                status_code=400,
                detail=f"Формат {suffix or '?'} не поддерживается. Нужен PDF, DOCX, TXT или MD.",
            )
        content = await upload.read()
        if len(content) > 25 * 1024 * 1024:
            raise HTTPException(status_code=413, detail=f"{upload.filename}: файл больше 25 МБ")
        path = upload_dir / _safe_name(upload.filename or f"document{suffix}")
        path.write_bytes(content)
        saved.append(path)
    try:
        service = get_service()
        report = await run_in_threadpool(service.ingest_paths, saved, False, True)
        return IngestResponse(ok=not report.errors, report=report.to_dict(), stats=service.stats())
    except Exception as exc:
        logger.exception("ingest failed")
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.post("/api/demo")
async def demo() -> dict:
    settings = get_settings()
    ensure_sample_documents(settings.raw_dir)
    try:
        service = get_service()
        report = await run_in_threadpool(
            service.ingest_paths, demo_files(settings.raw_dir), True, True
        )
        return {"ok": not report.errors, "report": report.to_dict(), "stats": service.stats()}
    except Exception as exc:
        logger.exception("demo failed")
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.post("/api/reset")
def reset() -> dict:
    try:
        service = get_service()
        service.reset()
        return {"ok": True, "stats": service.stats()}
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
