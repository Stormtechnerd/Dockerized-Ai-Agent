"""Document upload and listing. Files are stored per conversation for isolation."""

from __future__ import annotations

import re
import uuid
from pathlib import Path

from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile, status
from fastapi.concurrency import run_in_threadpool

from app.schemas import DocumentInfo, UploadResponse
from app.tools.document_reader import DocumentExtractionError, extract_text

router = APIRouter(prefix="/api/documents", tags=["documents"])

ALLOWED_TYPES = {".pdf": "pdf", ".txt": "txt"}
READ_CHUNK = 1024 * 256


def _safe_filename(name: str) -> str:
    base = Path(name or "document").name
    base = re.sub(r"[^A-Za-z0-9._ -]", "_", base).strip(" .") or "document"
    return base[:120]


@router.post("/upload", response_model=UploadResponse, status_code=status.HTTP_201_CREATED)
async def upload_document(
    request: Request,
    file: UploadFile = File(..., description="PDF or TXT file"),
    conversation_id: str | None = Form(default=None),
):
    state = request.app.state
    settings = state.settings
    db = state.db

    filename = _safe_filename(file.filename or "")
    ext = Path(filename).suffix.lower()
    if ext not in ALLOWED_TYPES:
        raise HTTPException(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, "Only .pdf and .txt files are supported.")
    file_type = ALLOWED_TYPES[ext]

    # Stream with a hard cap so oversized uploads are rejected without loading them fully.
    limit = settings.max_upload_bytes
    data = bytearray()
    while chunk := await file.read(READ_CHUNK):
        data.extend(chunk)
        if len(data) > limit:
            raise HTTPException(
                413,
                f"File exceeds the {settings.max_upload_mb} MB upload limit.",
            )
    if not data:
        raise HTTPException(422, "The uploaded file is empty.")

    if conversation_id:
        if not re.fullmatch(r"[a-f0-9]{32}", conversation_id) or not db.get_conversation(conversation_id):
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Conversation not found.")
    else:
        conversation_id = db.create_conversation(title=f"Document: {filename}"[:60])["id"]

    try:
        text = await run_in_threadpool(extract_text, bytes(data), file_type)
    except DocumentExtractionError as exc:
        raise HTTPException(422, str(exc)) from exc

    document_id = uuid.uuid4().hex
    target_dir = settings.upload_dir / conversation_id
    target_dir.mkdir(parents=True, exist_ok=True)
    stored = target_dir / f"{document_id}{ext}"
    stored.write_bytes(data)

    doc = db.add_document(
        conversation_id=conversation_id,
        document_id=document_id,
        filename=filename,
        file_type=file_type,
        stored_path=str(stored.relative_to(settings.storage_dir)),
        size_bytes=len(data),
        text=text,
    )
    db.update_conversation(conversation_id)
    return UploadResponse(
        conversation_id=conversation_id,
        document=DocumentInfo(**doc),
        preview=text[:500],
    )


@router.get("", response_model=list[DocumentInfo])
def list_documents(conversation_id: str, request: Request):
    db = request.app.state.db
    if not db.get_conversation(conversation_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Conversation not found.")
    return db.list_documents(conversation_id)
