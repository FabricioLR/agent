# Personal Agent — Architecture & v1 Design

## Vision
A self-hosted, single-user personal AI agent web application running entirely in Docker Compose with FastAPI, LangGraph, Postgres (`pgvector`), SearXNG, and React.

## Agreed Design Decisions

| Area | Decision |
| --- | --- |
| **Core v1 Capabilities** | Chat with long-term personal memory; Web search & URL fetching; Personal notes, tasks & reminders; Proactive/scheduled tasks (cron runs, briefings, reminders) |
| **LLM Providers** | Provider-agnostic via `.env` (OpenAI, Anthropic, Gemini, Ollama) |
| **Agent Runtime** | LangGraph state machine with Postgres checkpointing (`AsyncPostgresSaver`); fully autonomous for built-in v1 tools while keeping interrupt/resume hooks ready for future external tools |
| **Long-Term Memory** | Hybrid: `pgvector` semantic memory + structured facts/preferences; auto-extracted in background after chat turns + explicit agent tools (`save_memory`, `search_memory`, `update_memory`, `forget_memory`); viewable & editable in UI |
| **Embeddings** | External embedding provider configured via `.env` (`EMBEDDING_PROVIDER`, `EMBEDDING_MODEL`, `EMBEDDING_DIMENSIONS`) |
| **Web Search & Reading** | Self-hosted SearXNG container in Docker Compose + local `httpx`/`trafilatura` URL extractor (with SSRF guards) |
| **Worker & Scheduler** | Dedicated Python worker container backed by Postgres (no Redis), handling scheduled cron tasks, due reminders, and background memory extraction |
| **Proactive Notifications** | In-app notification inbox + linked conversation thread, pushed live via Postgres `LISTEN/NOTIFY` -> FastAPI SSE (plus optional Browser Notifications API) |
| **Frontend** | React + TypeScript + Vite + Tailwind CSS; multi-view workspace with left navigation rail (`Chat`, `Notes & Tasks`, `Memories`, `Schedules`, `Notifications`) |
| **Auth & Config** | No authentication (localhost / private network only); configuration via `.env` |
| **Backend Tooling** | FastAPI, `uv`, SQLAlchemy 2 async (`psycopg3`), Alembic migrations, Pydantic v2 |
| **Dev Workflow** | Single dev-oriented `docker-compose.yml` with hot reload and exposed ports (`frontend :5173`, `backend :8000`, `postgres :5432`) |

## Services in Docker Compose

1. **`postgres`** (`pgvector/pgvector:pg16`): Primary relational DB, `pgvector` embeddings, LangGraph checkpoints, job scheduling state, and `LISTEN/NOTIFY` event bus.
2. **`searxng`** (`searxng/searxng`): Internal self-hosted metasearch engine with JSON API enabled.
3. **`backend`** (FastAPI + uvicorn reload): REST API, SSE streaming (chat tokens/tool traces + live notifications), and Alembic migration runner.
4. **`worker`** (Python async worker): Executes background jobs from Postgres (cron schedules, due reminders, post-turn memory extraction) and emits Postgres `NOTIFY` events.
5. **`frontend`** (React + Vite + Tailwind): Hot-reloading dev UI with `/api` proxied to `backend:8000`.

## Iterative Roadmap

- **Milestone 0 (Current)**: Project skeleton, Docker Compose stack, Alembic + `pgvector`, worker heartbeat, and live end-to-end health check in the React workspace shell.
- **Milestone 1**: Conversation threads, LangGraph chat loop with `AsyncPostgresSaver`, provider-agnostic LLM factory, and SSE token/tool-call streaming in the Chat view.
- **Milestone 2**: Personal Notes, Tasks, and Reminders (Postgres schema, CRUD API, agent tools, and Notes & Tasks UI).
- **Milestone 3**: Web Search & URL Fetching tools (SearXNG client + SSRF-safe `httpx`/`trafilatura` reader + collapsible tool traces in Chat).
- **Milestone 4**: Hybrid Long-Term Memory (`pgvector` + structured facts, agent memory tools, background extraction worker job, and Memories inspector/editor UI).
- **Milestone 5**: Proactive Scheduled Tasks & Notifications (cron schedules, reminder firing, Postgres `LISTEN/NOTIFY` -> SSE live inbox, run logs, and Browser Notifications).
