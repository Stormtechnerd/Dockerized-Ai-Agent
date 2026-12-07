from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from app.schemas import HealthResponse

router = APIRouter(tags=["health"])


@router.get("/health", response_model=HealthResponse)
def health(request: Request):
    settings = request.app.state.settings
    db_ok = request.app.state.db.ping()
    body = HealthResponse(
        status="ok" if db_ok else "degraded",
        version=settings.app_version,
        mode=settings.effective_mode,
        database="ok" if db_ok else "unavailable",
    )
    return JSONResponse(body.model_dump(), status_code=200 if db_ok else 503)
