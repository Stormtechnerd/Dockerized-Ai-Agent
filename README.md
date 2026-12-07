# 🛰️ Dockerized AI Agent

**A research and task assistant with tool calling, memory and document analysis, packaged as two hardened containers that start with one command.**

```bash
docker compose up --build
```

Open **http://localhost:8501**. No API keys are needed to try it: without keys the agent runs in mock mode, and every tool except web search still works.

![CI/CD](https://img.shields.io/badge/CI%2FCD-GitHub%20Actions-2088FF?logo=githubactions&logoColor=white)
![Python](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-0.165-009688?logo=fastapi&logoColor=white)
![Streamlit](https://img.shields.io/badge/Streamlit-1.68-FF4B4B?logo=streamlit&logoColor=white)
![Docker](https://img.shields.io/badge/Docker-Compose-2496ED?logo=docker&logoColor=white)
![License](https://img.shields.io/badge/license-MIT-green)

![Chat with execution plan](docs/screenshots/chat-dark.png)

---

## Table of contents
[Problem](#problem-statement) · [Features](#features) · [Tech stack](#technology-stack) · [Architecture](#system-architecture) · [Structure](#project-structure) · [Prerequisites](#prerequisites) · [Quick start](#quick-start-docker) · [Configuration](#environment-configuration) · [Docker](#docker-setup) · [Local dev](#running-without-docker-local-development) · [API](#api-documentation) · [Screenshots](#screenshots) · [Testing](#testing) · [Troubleshooting](#troubleshooting) · [Roadmap](#future-improvements)

## Problem statement

AI agent demos often work on one laptop and break everywhere else. Python versions drift, dependencies
conflict, API keys get hard-coded, and state disappears when the process restarts. Many "agents" are also just chatbots
that guess at maths, invent search results and forget context.

This project shows how to build a **real agent**. The model plans, calls tools, observes the results and answers, with
honest failure modes. It is packaged so it runs **identically on any machine with Docker**: secrets are injected at
runtime, data is persisted in a volume, containers run as non-root with health checks, and CI proves all of this on every push.

## Features

**Agent**
- 🧠 **Tool-calling loop**: the model decides which tools to use, sees their results and iterates. The same loop runs in live and mock mode.
- 🗂️ **Task planning**: breaks complex requests into steps and tracks `pending → in progress → completed`, shown live in the UI.
- 💾 **Conversation memory**: history, execution traces and plans persist in SQLite and are fed back as context.
- 🛡️ **Safeguards**: step limit, tool-call budget, repeated-call loop detection, timeouts, and no shell or `eval`.
- 🎭 **Mock mode**: fully functional without paid credentials. Answers are built from real tool outputs and labelled as mock.

**Tools**
| | Tool | What it does |
|---|------|-------------|
| 🧮 | Calculator | Exact arithmetic through a safe AST evaluator. Supports `%`, `X% of Y`, `sqrt`, trig, logs and factorial. |
| 🌐 | Web research | Tavily search with an answer summary and source URLs. Reports *unavailable* instead of inventing results. |
| 📄 | Document analysis | PDF/TXT upload, extractive summaries, passage retrieval for Q&A. Isolated per conversation. |
| 🗂️ | Task planner | Creates, updates and reports step-by-step plans. |
| 📅 | Date & time | Current time in any IANA zone, date differences, business days, offsets and weekdays. |

**Interface**: a dark/light dashboard with sidebar navigation, conversation history, a new-conversation button, clear chat,
file upload, tool chips on each answer, an expandable execution trace, an agent activity timeline, an execution plan with a
progress bar, backend health badges, an animated "thinking" loader, and an agent status page.

**DevOps**: multi-stage `python:3.12-slim` images, non-root UID 10001, a read-only root filesystem with dropped capabilities,
health checks with `service_healthy` ordering, a named volume, a private network, restart policies, and a GitHub Actions pipeline
(test → Docker runtime verification → publish to GHCR).

## Technology stack

| Layer | Technology |
|-------|------------|
| Backend | Python 3.12, FastAPI 0.165, Uvicorn, Pydantic v2, pydantic-settings |
| Agent | Custom modular orchestrator (no framework lock-in), OpenAI Python SDK 3.x, function calling |
| LLM providers | OpenAI, or any OpenAI-compatible API (Gemini, Azure OpenAI, Ollama) via `OPENAI_BASE_URL` |
| Tools | Tavily Search API (httpx), pypdf, `zoneinfo` + `tzdata` |
| Frontend | Streamlit 1.68 with custom CSS (light/dark themes) |
| Storage | SQLite (WAL) + filesystem uploads in a Docker volume |
| DevOps | Docker, Docker Compose v2, GitHub Actions, GHCR |
| Testing | pytest, FastAPI TestClient, httpx MockTransport, Streamlit AppTest, stdlib smoke test |

## System architecture

```mermaid
flowchart LR
    U([Browser]) -->|:8501| FE[frontend<br/>Streamlit]
    FE -->|REST · agent-net| BE[backend<br/>FastAPI]
    BE --> O[Orchestrator<br/>bounded tool loop]
    O <--> L{{LLM adapter<br/>OpenAI-compatible / Mock}}
    O --> TOOLS[calculator · web_search · document_reader<br/>task_planner · datetime]
    BE --> V[(Volume: SQLite + uploads)]
```

**Workflow:** request → load memory → model selects tools → arguments validated → tools run with timing and contained errors →
results fed back → loop until an answer or a limit → reply, trace and plan saved → UI renders the activity timeline and plan.

Diagrams, the database schema, the security model and design decisions are in **[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)**.

## Project structure

```
dockerized-ai-agent/
├── backend/
│   ├── app/
│   │   ├── main.py              # FastAPI app factory, lifespan, error handling
│   │   ├── config.py            # env-based settings (mock-mode resolution)
│   │   ├── schemas.py           # Pydantic request/response models
│   │   ├── agent/
│   │   │   ├── orchestrator.py  # reason → act → observe loop + safeguards
│   │   │   ├── llm.py           # OpenAI-compatible adapter
│   │   │   ├── mock_llm.py      # rule-based stand-in model (mock mode)
│   │   │   ├── memory.py        # conversation memory
│   │   │   └── prompts.py       # system prompt
│   │   ├── tools/               # calculator, web_search, document_reader, task_planner, datetime_tool
│   │   ├── routes/              # chat.py, documents.py, health.py
│   │   └── database/db.py       # SQLite repository
│   ├── tests/                   # 62 tests: tools, agent loop, API, persistence
│   ├── requirements.txt         # pinned runtime deps
│   └── Dockerfile
├── frontend/
│   ├── app.py                   # entry point + page routing
│   ├── components/              # api_client, sidebar, chat/documents/status pages, widgets, theme
│   ├── styles/app.css           # design system (CSS variables, light/dark)
│   ├── .streamlit/config.toml
│   ├── tests/                   # Streamlit AppTest UI tests
│   └── Dockerfile
├── scripts/
│   ├── smoke_test.py            # end-to-end check against a running stack (stdlib only)
│   └── capture_screenshots.py   # regenerates README screenshots (dev tool)
├── docs/ARCHITECTURE.md · docs/screenshots/
├── .github/workflows/ci.yml     # test → docker verify → publish
├── storage/                     # local-dev data dir (Docker uses a named volume instead)
├── docker-compose.yml · .dockerignore · .env.example · LICENSE
```

## Prerequisites

| To… | You need |
|-----|----------|
| Run with Docker (recommended) | [Docker Desktop](https://www.docker.com/products/docker-desktop/) (Windows/macOS) or Docker Engine + Compose **v2.24+** (Linux). On Windows, Docker Desktop needs WSL 2 (`wsl --install`). |
| Develop locally | Python 3.11+ |
| Live LLM answers (optional) | An OpenAI API key, or another OpenAI-compatible key such as Gemini |
| Web research (optional) | A [Tavily](https://tavily.com) API key (free tier available) |

## Quick start (Docker)

```bash
git clone <your-repo-url> dockerized-ai-agent
cd dockerized-ai-agent

# 1. (optional) configure keys. Skip this to run in mock mode.
cp .env.example .env            # Windows PowerShell: Copy-Item .env.example .env
#    then edit .env and set OPENAI_API_KEY / TAVILY_API_KEY

# 2. build and start everything
docker compose up --build
```

| Service | URL |
|---------|-----|
| Dashboard | http://localhost:8501 |
| API | http://localhost:8000 |
| Interactive API docs (Swagger) | http://localhost:8000/docs |
| Health | http://localhost:8000/health |

Try these prompts:
- `What is (1250 * 18%) + sqrt(144)?`
- `Create a step-by-step plan to research Docker, then write a Dockerfile, then deploy the container`, then `mark step 1 as done`
- Upload a PDF, then `Summarize the document` or `What does the document say about revenue?`
- `How many days until 2027-01-01?`
- `Search the web for the latest stable Python release` (needs `TAVILY_API_KEY`)

## Environment configuration

All configuration comes from environment variables, which Compose reads from `.env` at **runtime**. Nothing secret is baked into images.

| Variable | Default | Description |
|----------|---------|-------------|
| `AI_PROVIDER` | `openai` | `openai` (any OpenAI-compatible API) or `mock` |
| `OPENAI_API_KEY` | *(empty)* | If empty, the agent automatically runs in mock mode |
| `OPENAI_MODEL` | `gpt-4o-mini` | Any chat model that supports tool calling |
| `OPENAI_BASE_URL` | *(empty)* | Optional OpenAI-compatible endpoint, e.g. `https://generativelanguage.googleapis.com/v1beta/openai/` for Gemini or `http://host.docker.internal:11434/v1` for Ollama |
| `MOCK_MODE` | `false` | `true` forces mock mode even if a key is set |
| `TAVILY_API_KEY` | *(empty)* | Enables the web research tool |
| `MAX_AGENT_STEPS` | `6` | LLM round-trips per request |
| `MAX_TOOL_CALLS` | `10` | Tool executions per request |
| `LLM_TIMEOUT_SECONDS` | `60` | Timeout per LLM call |
| `MAX_UPLOAD_MB` | `10` | Upload size limit |
| `BACKEND_PORT` / `FRONTEND_PORT` | `8000` / `8501` | Host ports |

**Mode resolution:** the agent uses the live LLM only when `OPENAI_API_KEY` is set, `MOCK_MODE` is not `true` and `AI_PROVIDER` is not `mock`. The current mode and the reason for it appear on the **Agent Status** page and at `GET /api/agent/status`.

## Docker setup

| File | Purpose |
|------|---------|
| `backend/Dockerfile` | Two-stage build: a builder venv with pinned deps, then a slim runtime. Non-root user `app` (UID 10001), `/app/storage` volume, stdlib `HEALTHCHECK` on `/health`, Uvicorn `CMD`. |
| `frontend/Dockerfile` | Same pattern for Streamlit, with a health check on `/_stcore/health`. |
| `docker-compose.yml` | `backend` + `frontend` on the private `agent-net` network. Named volume `dockerized-ai-agent-data`, `restart: unless-stopped`, health checks, frontend waits for a healthy backend, read-only root FS, `cap_drop: ALL`, `no-new-privileges`. |
| `.dockerignore` | Excludes `.env`, virtualenvs, `.git`, caches, tests, docs and local data, giving a small context with no secrets. |
| `.env.example` | Template for runtime configuration |

Common commands:

```bash
docker compose up --build -d        # start in the background
docker compose ps                   # status + health
docker compose logs -f backend      # follow backend logs
docker compose restart              # restart: data is kept
docker compose down                 # stop and remove containers: data is kept in the volume
docker compose down -v              # also DELETE the data volume
docker compose exec backend id      # confirm the non-root user (uid=10001)
python scripts/smoke_test.py        # end-to-end check against the running stack
```

> **Persistence:** conversations, plans and uploaded documents live in the `dockerized-ai-agent-data` volume, so they survive restarts, `down`/`up` and rebuilds. CI checks this on every push.

## Running without Docker (local development)

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate      macOS/Linux: source .venv/bin/activate
pip install -r backend/requirements-dev.txt -r frontend/requirements-dev.txt

# terminal 1: API (reads the repo-root .env if present)
cd backend
# macOS/Linux:  STORAGE_DIR=../storage uvicorn app.main:app --reload --port 8000
# PowerShell:   $env:STORAGE_DIR="../storage"; uvicorn app.main:app --reload --port 8000

# terminal 2: dashboard
cd frontend
streamlit run app.py                                 # BACKEND_URL defaults to http://localhost:8000
```

## API documentation

Interactive OpenAPI docs are served at **`/docs`** (Swagger) and **`/redoc`**.

| Method | Endpoint | Description | Success | Errors |
|--------|----------|-------------|---------|--------|
| `GET` | `/health` | Liveness + database check | 200 | 503 if the database is unavailable |
| `POST` | `/api/chat` | Run the agent on a message | 200 | 404 unknown conversation · 422 validation · 502 LLM provider error |
| `GET` | `/api/conversations` | List conversations (`?limit=`) | 200 | |
| `GET` | `/api/conversations/{id}` | Messages, traces, documents and plan | 200 | 404 |
| `DELETE` | `/api/conversations/{id}` | Delete a conversation and its files | 204 | 404 |
| `POST` | `/api/documents/upload` | Multipart `file` (+ optional `conversation_id`) | 201 | 404 · 413 too large · 415 wrong type · 422 empty or unreadable |
| `GET` | `/api/documents?conversation_id=` | List a conversation's documents | 200 | 404 |
| `GET` | `/api/agent/status` | Mode, model, tool availability, limits, stats | 200 | |

<details>
<summary><b>Example: <code>POST /api/chat</code></b></summary>

```bash
curl -X POST http://localhost:8000/api/chat \
  -H "Content-Type: application/json" \
  -d '{"message": "What is (1250 * 18%) + sqrt(144)?"}'
```

```json
{
  "conversation_id": "9f0c…",
  "message_id": "1b2e…",
  "reply": "### 🧮 Calculation\n`(1250 * 18%) + sqrt(144)` = **237** …",
  "trace": [
    {"step": 1, "tool": "calculator", "label": "Calculator",
     "arguments": {"expression": "(1250 * 18%) + sqrt(144)"},
     "status": "success", "summary": "(1250 * 18%) + sqrt(144) = 237", "duration_ms": 0}
  ],
  "plan": null,
  "mode": "mock",
  "model": "mock-rules-v1",
  "steps": 2,
  "tool_calls": 1,
  "stop_reason": "completed",
  "duration_ms": 9
}
```
</details>

<details>
<summary><b>Example: upload a document</b></summary>

```bash
curl -F "file=@report.pdf" -F "conversation_id=<id>" http://localhost:8000/api/documents/upload
```
</details>

## Screenshots

| | |
|---|---|
| ![Home](docs/screenshots/home.png) **Home**: suggestions, activity, plan and upload panels | ![Light theme](docs/screenshots/chat-light.png) **Light theme**: plan tracking with tool chips |
| ![Documents](docs/screenshots/documents.png) **Document analysis**: summary from an uploaded file | ![Status](docs/screenshots/status.png) **Agent status**: mode, safeguards and tool availability |

To regenerate them against a running stack: `pip install playwright` then `python scripts/capture_screenshots.py <conversation_id>`. The script uses your installed Edge or Chrome.

## Testing

```bash
# backend: 62 tests covering tools, the agent loop, safeguards, API, isolation and persistence
cd backend && python -m pytest

# frontend: Streamlit AppTest UI tests
cd frontend && python -m pytest

# end-to-end against a running stack (Docker or local), standard library only
python scripts/smoke_test.py
docker compose restart && python scripts/smoke_test.py --verify-persistence
```

What is covered:

| Area | Examples |
|------|----------|
| Calculator | Correct results, `%` semantics, rejects `__import__`, `open()`, huge powers, division by zero |
| Web search | Unavailable without a key, response parsing (mocked HTTP), 401/429/500 and timeouts are never reported as success |
| Documents | PDF/TXT extraction, corrupt or binary rejection, retrieval, summaries, **cross-conversation isolation** |
| Task planner | Decomposition, status transitions, progress, invalid updates |
| Date & time | Time zones, differences, business days, invalid input |
| Orchestrator | Tool results fed back correctly, unknown tools and bad args contained, **step limit, tool budget, loop detection**, memory context |
| API | Status codes (200/201/204/404/413/415/422/500), validation, history, deletion, **data survives an app restart**, no leaked internals |
| UI | Renders offline, chat round-trip, suggestion buttons, all pages, theme toggle |
| Docker (CI) | Build, health, non-root, no `.env` in image, smoke test, persistence across `restart` and `down`/`up` |

## Troubleshooting

| Symptom | Fix |
|---------|-----|
| `docker: command not found` / `docker compose` unknown | Install Docker Desktop. On Windows run `wsl --install` first and reboot. |
| `env_file` / `required` error from Compose | Upgrade to Docker Compose v2.24+, or create an empty `.env` (`cp .env.example .env`). |
| Port 8000 or 8501 already in use | Set `BACKEND_PORT=8080` / `FRONTEND_PORT=8502` in `.env`. |
| UI shows **Backend offline** | `docker compose ps`, then `docker compose logs backend`. The frontend starts only after the backend is healthy. |
| Always in **Mock mode** | Check that `OPENAI_API_KEY` is in `.env` and `MOCK_MODE` isn't `true`, then run `docker compose up -d` again to recreate the containers. The status page shows the reason. |
| `502: The AI provider rejected the API key` / `quota` | Invalid key, or the account has no credits. Check `OPENAI_MODEL` supports tool calling. |
| Web research says *unavailable* | Expected without `TAVILY_API_KEY`. The agent never invents search results. |
| "No extractable text" on upload | Scanned/image-only PDFs have no text layer (OCR is on the roadmap). |
| Need a clean slate | `docker compose down -v` deletes the data volume. |

## Future improvements

- Streaming responses (SSE) with live tool events
- OCR for scanned PDFs, plus embeddings/vector search for large document sets
- Authentication and per-user workspaces
- Postgres option and Alembic migrations
- Kubernetes manifests and a Helm chart, OpenTelemetry tracing
- More tools (unit conversion, code sandbox in a separate locked-down container)

## License

[MIT](LICENSE)
