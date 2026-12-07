"""Document analysis: text extraction (PDF/TXT), retrieval and extractive summaries.

Documents are always looked up through the current conversation id, so a
conversation can never read files uploaded to another conversation."""

from __future__ import annotations

import io
import re
from collections import Counter
from typing import Any

from pypdf import PdfReader
from pypdf.errors import PdfReadError

from app.tools.base import BaseTool, ToolContext, ToolResult

READ_WINDOW_CHARS = 6000
CHUNK_CHARS = 900
MAX_PDF_PAGES = 300

STOPWORDS = set(
    """a about above after again against all am an and any are as at be because been before being
    below between both but by can could did do does doing down during each few for from further had
    has have having he her here hers herself him himself his how i if in into is it its itself just
    me more most my myself no nor not now of off on once only or other our ours ourselves out over
    own same she should so some such than that the their theirs them themselves then there these
    they this those through to too under until up very was we were what when where which while who
    whom why will with would you your yours yourself yourselves document file pdf text please tell
    say says said according summarize summary what's whats""".split()
)


class DocumentExtractionError(ValueError):
    pass


# ---------------------------------------------------------------------------- extraction
def extract_text(data: bytes, file_type: str) -> str:
    """Extract plain text from PDF or TXT bytes. Raises DocumentExtractionError."""
    if file_type == "pdf":
        if not data.startswith(b"%PDF"):
            raise DocumentExtractionError("File is not a valid PDF.")
        try:
            reader = PdfReader(io.BytesIO(data))
            if reader.is_encrypted:
                raise DocumentExtractionError("Encrypted PDFs are not supported.")
            pages = []
            for page in reader.pages[:MAX_PDF_PAGES]:
                pages.append(page.extract_text() or "")
        except DocumentExtractionError:
            raise
        except (PdfReadError, ValueError, KeyError, TypeError) as exc:
            raise DocumentExtractionError("The PDF could not be read (it may be corrupted).") from exc
        text = "\n\n".join(p.strip() for p in pages if p.strip())
    elif file_type == "txt":
        if b"\x00" in data[:4096]:
            raise DocumentExtractionError("File appears to be binary, not plain text.")
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = data.decode("latin-1")
    else:
        raise DocumentExtractionError("Unsupported file type.")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    if not text:
        raise DocumentExtractionError(
            "No extractable text found (scanned/image-only PDFs are not supported)."
        )
    return text


# ---------------------------------------------------------------------------- retrieval
def _tokens(text: str) -> list[str]:
    return [t for t in re.findall(r"[a-z0-9]+", text.lower()) if t not in STOPWORDS and len(t) > 1]


def split_sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[.!?])\s+|\n{2,}", text)
    return [p.strip() for p in parts if len(p.strip()) > 20]


def chunk_text(text: str, size: int = CHUNK_CHARS) -> list[str]:
    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    chunks: list[str] = []
    current = ""
    for para in paragraphs:
        while len(para) > size:  # hard-split very long paragraphs
            chunks.append(para[:size])
            para = para[size:]
        if len(current) + len(para) + 2 > size and current:
            chunks.append(current)
            current = para
        else:
            current = f"{current}\n\n{para}" if current else para
    if current:
        chunks.append(current)
    return chunks


def search_chunks(text: str, query: str, top_k: int = 4) -> list[dict[str, Any]]:
    """Rank chunks by query-term overlap (TF weighted, IDF-ish across chunks)."""
    query_terms = set(_tokens(query))
    chunks = chunk_text(text)
    if not query_terms or not chunks:
        return []
    chunk_tokens = [Counter(_tokens(c)) for c in chunks]
    doc_freq = Counter(t for ct in chunk_tokens for t in set(ct) if t in query_terms)
    scored = []
    for idx, (chunk, counts) in enumerate(zip(chunks, chunk_tokens)):
        score = sum(
            (1 + counts[t] ** 0.5) * (1 / doc_freq[t]) for t in query_terms if counts.get(t)
        )
        if score > 0:
            scored.append({"chunk_index": idx, "score": round(score, 3), "text": chunk})
    scored.sort(key=lambda s: s["score"], reverse=True)
    return scored[:top_k]


def extractive_summary(text: str, max_sentences: int = 6) -> list[str]:
    """Pick the most representative sentences (frequency scoring), in original order."""
    sentences = split_sentences(text)
    if len(sentences) <= max_sentences:
        return sentences
    freq = Counter(_tokens(text))
    if not freq:
        return sentences[:max_sentences]
    top = freq.most_common(1)[0][1]
    scores = []
    for i, sent in enumerate(sentences):
        toks = _tokens(sent)
        if not toks:
            continue
        score = sum(freq[t] / top for t in toks) / (len(toks) ** 0.6)
        if i < 3:
            score *= 1.15  # leading sentences tend to carry the topic
        scores.append((score, i))
    best = sorted(sorted(scores, reverse=True)[:max_sentences], key=lambda s: s[1])
    return [sentences[i] for _, i in best]


# ---------------------------------------------------------------------------- tool
class DocumentReaderTool(BaseTool):
    name = "document_reader"
    label = "Document Analysis"
    description = (
        "Work with PDF/TXT documents the user uploaded to THIS conversation. Actions: "
        "'list' (show uploaded documents), 'summarize' (key sentences + opening text of a "
        "document), 'search' (find passages relevant to a question — use before answering "
        "questions about a document), 'read' (read raw text from a character offset). "
        "document_id is optional and defaults to the most recently uploaded document."
    )
    parameters = {
        "type": "object",
        "properties": {
            "action": {"type": "string", "enum": ["list", "summarize", "search", "read"]},
            "document_id": {"type": "string", "description": "Optional document id."},
            "question": {"type": "string", "description": "Question or keywords for 'search'."},
            "offset": {"type": "integer", "minimum": 0, "description": "Char offset for 'read'."},
        },
        "required": ["action"],
        "additionalProperties": False,
    }

    def _resolve(self, args: dict[str, Any], ctx: ToolContext) -> dict[str, Any] | ToolResult:
        docs = ctx.db.list_documents(ctx.conversation_id)
        if not docs:
            return ToolResult.failure(
                "No documents have been uploaded to this conversation. Ask the user to upload a PDF or TXT file."
            )
        doc_id = (args.get("document_id") or "").strip()
        if doc_id:
            doc = ctx.db.get_document(ctx.conversation_id, doc_id)
            if not doc:
                # also allow lookup by filename for convenience
                match = next((d for d in docs if d["filename"].lower() == doc_id.lower()), None)
                doc = ctx.db.get_document(ctx.conversation_id, match["id"]) if match else None
            if not doc:
                return ToolResult.failure(f"Document '{doc_id}' was not found in this conversation.")
            return doc
        return ctx.db.get_document(ctx.conversation_id, docs[-1]["id"])  # type: ignore[return-value]

    def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        action = str(args.get("action", "")).strip().lower()
        if action == "list":
            docs = ctx.db.list_documents(ctx.conversation_id)
            return ToolResult.success(
                action="list",
                documents=[
                    {k: d[k] for k in ("id", "filename", "file_type", "char_count", "created_at")}
                    for d in docs
                ],
            )
        if action not in {"summarize", "search", "read"}:
            return ToolResult.failure("action must be one of: list, summarize, search, read.")

        doc = self._resolve(args, ctx)
        if isinstance(doc, ToolResult):
            return doc
        text: str = doc["text"]
        meta = {"document_id": doc["id"], "filename": doc["filename"], "char_count": len(text)}

        if action == "summarize":
            return ToolResult.success(
                action="summarize",
                **meta,
                key_sentences=extractive_summary(text, 6),
                opening_text=text[:READ_WINDOW_CHARS],
                truncated=len(text) > READ_WINDOW_CHARS,
            )
        if action == "search":
            question = str(args.get("question", "")).strip()
            if not question:
                return ToolResult.failure("'search' requires a question.")
            passages = search_chunks(text, question)
            return ToolResult.success(
                action="search", **meta, question=question, passages=passages,
                note=None if passages else "No passages matched the question terms.",
            )
        try:
            offset = max(0, int(args.get("offset") or 0))
        except (TypeError, ValueError):
            offset = 0
        window = text[offset : offset + READ_WINDOW_CHARS]
        return ToolResult.success(
            action="read", **meta, offset=offset, text=window,
            next_offset=offset + len(window) if offset + len(window) < len(text) else None,
        )

    def summarize(self, result: ToolResult) -> str:
        if not result.ok:
            return result.error or "failed"
        d = result.data
        if d.get("action") == "list":
            return f"{len(d['documents'])} document(s) available"
        if d.get("action") == "search":
            return f"{len(d['passages'])} passage(s) from {d['filename']}"
        return f"{d['action']} {d['filename']}"
