# Architecture

This document explains how the Dockerized AI Agent is put together and why.

## 1. System overview

```mermaid
flowchart LR
    U([User / Browser]) -->|:8501| FE[Frontend container<br/>Streamlit dashboard]
    FE -->|HTTP JSON<br/>agent-net| BE[Backend container<br/>FastAPI + agent]
    BE --> ORCH[Agent orchestrator<br/>bounded tool loop]
    ORCH <--> LLM{{LLM adapter<br/>OpenAI-compatible or Mock}}
    ORCH --> T1[calculator]
    ORCH --> T2[web_search]
    ORCH --> T3[document_reader]
    ORCH --> T4[task_planner]
    ORCH --> T5[datetime]
    T2 -->|HTTPS| TAV[(Tavily API)]
    LLM -->|HTTPS| OAI[(OpenAI / Gemini / Ollama)]
    BE --> DB[(SQLite<br/>conversations · messages · plans · documents)]
    BE --> FS[(uploads/&lt;conversation_id&gt;/)]
    DB & FS --- VOL[[Docker volume<br/>dockerized-ai-agent-data]]
```

| Container | Image | Port | Responsibility |
|-----------|-------|------|----------------|
| `backend` | `backend/Dockerfile` | 8000 | REST API, agent loop, tools, persistence |
| `frontend` | `frontend/Dockerfile` | 8501 | Dashboard UI; talks to the backend only through the API |

Both containers sit on a private bridge network (`agent-net`); the frontend reaches the backend by its
service name (`http://backend:8000`). Only the backend writes state, and all of it lives in one named volume.

## 2. Agent workflow

```mermaid
sequenceDiagram
    participant UI as Frontend
    participant API as POST /api/chat
    participant O as Orchestrator
    participant M as LLM (or Mock)
    participant T as Tool registry
    participant DB as SQLite

    UI->>API: {message, conversation_id?}
    API->>DB: create/load conversation
    API->>O: run(conversation_id, message)
    O->>DB: load last N messages (memory) + document list
    loop until final answer or a limit is hit
        O->>M: system prompt + history + tool results + tool schemas
        M-->>O: tool_calls[] or final text
        O->>T: validate name + required args, execute (timed, errors contained)
        T-->>O: {status: success | error | unavailable, data}
    end
    O-->>API: reply + trace + plan + stop_reason
    API->>DB: store user + assistant messages (with trace & plan)
    API-->>UI: ChatResponse
```

1. **Understand.** The system prompt states the tools, the honesty rules and the documents uploaded to this conversation.
2. **Choose tools.** The model returns OpenAI-style `tool_calls`. Only names in the registry can run, so there is no shell and no `eval`.
3. **Plan.** For multi-part requests the model calls `task_planner.create` and later `update` to track progress.
4. **Act and observe.** Each result goes back to the model as a `tool` message with a uniform envelope.
5. **Answer.** The model writes the final Markdown answer, and the trace and plan come back to the UI.
6. **Remember.** Messages, traces and plans are saved, and later turns reload the last `HISTORY_WINDOW` messages.

### Safeguards against runaway loops

| Guard | Default | Behaviour |
|-------|---------|-----------|
| `MAX_AGENT_STEPS` | 6 | LLM round-trips per request. When reached, the model is asked for a final answer with tools disabled. |
| `MAX_TOOL_CALLS` | 10 | Tool executions per request. Rejected and invalid calls count too. |
| Repeated-call detection | 2 | The same tool with identical arguments is blocked after the 2nd attempt. |
| `LLM_TIMEOUT_SECONDS` | 60 | Timeout for each LLM call (1 retry). |
| Search timeout | 15 s | Tavily request timeout. |

`stop_reason` in every response reports which guard ended the run: `completed`, `max_steps`,
`max_tool_calls` or `loop_detected`.

## 3. LLM adapters

Both adapters implement `complete(messages, tools, allow_tools) -> LLMResponse`, so **the same orchestrator loop
runs in both modes**:

- **`OpenAIChatModel`**: any OpenAI-compatible Chat Completions endpoint. Set `OPENAI_BASE_URL` for Gemini, Azure or Ollama.
  Provider errors (bad key, quota, timeout, unknown model) become safe messages sent as HTTP 502.
- **`MockChatModel`**: used when `MOCK_MODE=true` or when no `OPENAI_API_KEY` is set. It picks tools with
  transparent keyword rules and builds its answer **only from the real tool outputs**. Every mock answer
  carries a notice saying so. This keeps the project fully demoable and testable without paid credentials.

## 4. Tools

Every tool returns `ToolResult(status, data, error)` where `status` is:

- `success`: real data was produced.
- `error`: the input was invalid or the operation failed, with a user-safe message.
- `unavailable`: the capability could not run at all (no API key, provider down, rate-limited).
  The prompt and the mock composer both forbid presenting this as a result.

| Tool | Highlights |
|------|------------|
| `calculator` | Whitelisted AST evaluator. Handles `%`, `X% of Y` and math functions. Guards against huge powers and factorials. No `eval`. |
| `web_search` | Tavily `POST /search` with a Bearer key. Maps timeouts and 401/403/429 to `unavailable`. Snippets are trimmed. |
| `document_reader` | `list / summarize / search / read`. **Every lookup is scoped by `conversation_id`**, so one conversation can't read another's files. |
| `task_planner` | `create / update / get`. Plans persist per conversation, and steps move `pending → in_progress → completed`. |
| `datetime` | `now / difference / add / weekday`. IANA time zones come from the bundled `tzdata`, and business days are counted. |

## 5. Persistence

SQLite (WAL mode, foreign keys with `ON DELETE CASCADE`) at `$STORAGE_DIR/agent.db`:

```
conversations(id, title, created_at, updated_at)
messages(id, conversation_id → conversations, role, content, trace JSON, plan JSON, created_at)
documents(id, conversation_id → conversations, filename, file_type, stored_path, size_bytes, char_count, text, created_at)
plans(conversation_id PK → conversations, goal, steps JSON, created_at, updated_at)
```

Original uploads are stored at `$STORAGE_DIR/uploads/<conversation_id>/<document_id>.<ext>`. Deleting a
conversation cascades to its rows and removes its upload folder.

In Docker, `$STORAGE_DIR=/app/storage` is a **named volume**, so data survives `docker compose restart`,
`down`/`up` and image rebuilds. Only `docker compose down -v` deletes it.

## 6. Security model

- **Secrets** are read from the environment at runtime (`env_file: .env`). `.env` is excluded by both
  `.gitignore` and `.dockerignore`, and CI checks that the image contains no `.env`.
- **Containers** run as UID 10001 with a read-only root filesystem, `no-new-privileges`, all Linux
  capabilities dropped, and `tmpfs` for scratch space. The only writable persistent path is the volume.
- **Uploads**: only `.pdf` and `.txt` are accepted. Size is capped while the upload streams (`MAX_UPLOAD_MB`), PDFs need the `%PDF` magic
  header, binary text files are rejected, and filenames are sanitised. Files are stored under generated IDs, never user-supplied paths.
- **API**: Pydantic validates every request (message length, 32-hex conversation IDs). Unhandled exceptions
  return a generic `500 Internal server error` while details go only to the server log.
- **Agent**: no shell or code execution, a whitelisted tool registry, required-argument validation and execution limits.

## 7. Docker images

Both images use a **two-stage build** on `python:3.12-slim`:

1. `builder` creates `/opt/venv` and installs the pinned requirements. This layer is cached until `requirements.txt` changes.
2. `runtime` copies only the virtualenv and the application code, creates the non-root user, and declares
   `HEALTHCHECK` and `CMD`.

Health checks use the Python standard library (`urllib`), because slim images have no `curl`. Compose starts the
frontend only after the backend reports **healthy** (`depends_on: condition: service_healthy`).

## 8. CI/CD (`.github/workflows/ci.yml`)

| Job | What it proves |
|-----|----------------|
| `test` | 62 backend tests (tools, agent loop, limits, API, isolation, persistence) and 6 frontend UI tests |
| `docker` | `compose config` is valid, images build, the stack becomes healthy, containers are non-root, no `.env` is in the image, the end-to-end smoke test passes, and data survives `restart` and `down`/`up` |
| `publish` | On `main` or `v*` tags, pushes `ghcr.io/<owner>/<repo>-backend` and `-frontend` with layer caching |
