# Personal Agent — Full v1 Implementation Plan

This document specifies the complete engineering plan for building the self-hosted Personal Agent web application across Milestones 0 through 5. Architecture decisions are summarized in [DESIGN.md](./DESIGN.md).

---

## System Architecture Overview

```
┌────────────────────────────────────────────────────────────────────┐
│                        Docker Compose Stack                        │
│                                                                    │
│  ┌──────────────────────┐    /api (Vite proxy)    ┌─────────────┐  │
│  │ frontend (:5173)     │ ──────────────────────► │ backend     │  │
│  │ React + Vite + TW    │ ◄──── SSE streams ───── │ FastAPI     │  │
│  └──────────────────────┘                         │ (:8000)     │  │
│                                                   │ + LangGraph │  │
│                                                   └──────┬──────┘  │
│                                                          │         │
│                         ┌────────────────────────────────┼──────┐  │
│                         ▼                                ▼      ▼  │
│  ┌─────────────────────────────┐   ┌────────────────┐  ┌─────────┐ │
│  │ postgres (:5432)            │   │ worker         │  │ searxng │ │
│  │ pgvector/pgvector:pg16      │◄──│ Python async   │  │ (:8080) │ │
│  │ - App tables + pgvector     │   │ - Cron runner  │  │ JSON    │ │
│  │ - LangGraph checkpoints     │──►│ - Reminders    │  │ search  │ │
│  │ - LISTEN/NOTIFY event bus   │   │ - Memory jobs  │  └─────────┘ │
│  └─────────────────────────────┘   └────────────────┘              │
└────────────────────────────────────────────────────────────────────┘
```

### Key Technical Conventions
- **Single Postgres driver**: `psycopg3` (`psycopg[binary,pool]`) shared by SQLAlchemy 2 (`postgresql+psycopg://`), Alembic, LangGraph `AsyncPostgresSaver`, and `LISTEN/NOTIFY`.
- **No Redis**: Background jobs, cron state, and worker coordination live in Postgres tables using `SELECT ... FOR UPDATE SKIP LOCKED`; live push notifications use Postgres `LISTEN/NOTIFY` bridged to FastAPI SSE (`/api/events`).
- **Provider-agnostic LLMs & Embeddings**: Configured exclusively via `.env` (`LLM_PROVIDER`, `LLM_MODEL`, `EMBEDDING_PROVIDER`, `EMBEDDING_MODEL`, `EMBEDDING_DIMENSIONS`). Supports `openai`, `anthropic`, `google_genai`, `ollama`, plus a deterministic `mock` provider for automated testing.
- **No authentication**: Designed for localhost / private network personal use.
- **Human-in-the-loop readiness**: LangGraph compiled with `AsyncPostgresSaver`; all built-in v1 tools auto-execute, while the graph structure preserves clean seams for `interrupt()` approvals on future external integrations.

---

## Complete Postgres Schema Blueprint

### Milestone 0 (Completed)
- Extension: `CREATE EXTENSION IF NOT EXISTS vector;`
- `worker_heartbeats`
  - `worker_id` `VARCHAR(100) PK`
  - `status` `VARCHAR(32) NOT NULL`
  - `last_seen_at` `TIMESTAMPTZ NOT NULL`

### Milestone 1 — Conversations & LangGraph Checkpoints
- LangGraph managed tables created via `AsyncPostgresSaver.setup()` (`checkpoints`, `checkpoint_blobs`, `checkpoint_writes`, `checkpoint_migrations`).
- `conversations`
  - `id` `UUID PK` (also used as LangGraph `thread_id`)
  - `title` `VARCHAR(255) NOT NULL DEFAULT 'New chat'`
  - `source` `VARCHAR(32) NOT NULL DEFAULT 'chat'` (`chat` | `schedule` | `reminder`)
  - `created_at` `TIMESTAMPTZ NOT NULL DEFAULT NOW()`
  - `updated_at` `TIMESTAMPTZ NOT NULL DEFAULT NOW()` (indexed)
- `messages`
  - `id` `UUID PK`
  - `conversation_id` `UUID NOT NULL REFERENCES conversations(id) ON DELETE CASCADE` (indexed)
  - `role` `VARCHAR(32) NOT NULL` (`user` | `assistant` | `tool` | `system`)
  - `content` `TEXT NOT NULL DEFAULT ''`
  - `tool_calls` `JSONB NULL` (list of `{id, name, args, output, status}` for collapsible UI traces)
  - `created_at` `TIMESTAMPTZ NOT NULL DEFAULT NOW()` (indexed)

### Milestone 2 — Personal Notes, Tasks, and Reminders *(Completed)*
- `notes`
  - `id` `UUID PK`
  - `title` `VARCHAR(255) NOT NULL`
  - `content` `TEXT NOT NULL DEFAULT ''` (Markdown)
  - `tags` `TEXT[] NOT NULL DEFAULT '{}'`
  - `pinned` `BOOLEAN NOT NULL DEFAULT FALSE`
  - `created_at` `TIMESTAMPTZ NOT NULL DEFAULT NOW()`
  - `updated_at` `TIMESTAMPTZ NOT NULL DEFAULT NOW()`
- `tasks`
  - `id` `UUID PK`
  - `title` `VARCHAR(255) NOT NULL`
  - `description` `TEXT NOT NULL DEFAULT ''`
  - `status` `VARCHAR(24) NOT NULL DEFAULT 'todo'` (`todo` | `in_progress` | `done`)
  - `priority` `VARCHAR(16) NOT NULL DEFAULT 'medium'` (`low` | `medium` | `high`)
  - `due_at` `TIMESTAMPTZ NULL` (indexed)
  - `completed_at` `TIMESTAMPTZ NULL`
  - `created_at` `TIMESTAMPTZ NOT NULL DEFAULT NOW()`
  - `updated_at` `TIMESTAMPTZ NOT NULL DEFAULT NOW()`
- `reminders`
  - `id` `UUID PK`
  - `title` `VARCHAR(255) NOT NULL`
  - `message` `TEXT NOT NULL DEFAULT ''`
  - `remind_at` `TIMESTAMPTZ NOT NULL` (indexed)
  - `status` `VARCHAR(24) NOT NULL DEFAULT 'pending'` (`pending` | `fired` | `dismissed` | `cancelled`)
  - `task_id` `UUID NULL REFERENCES tasks(id) ON DELETE SET NULL`
  - `fired_at` `TIMESTAMPTZ NULL`
  - `created_at` `TIMESTAMPTZ NOT NULL DEFAULT NOW()`

### Milestone 4 — Hybrid Long-Term Memory
- `memories`
  - `id` `UUID PK`
  - `category` `VARCHAR(48) NOT NULL DEFAULT 'fact'` (`profile` | `preference` | `fact` | `project` | `person`)
  - `key` `VARCHAR(120) NULL` (optional canonical key for structured upsert/dedup)
  - `content` `TEXT NOT NULL`
  - `importance` `SMALLINT NOT NULL DEFAULT 3` (1–5)
  - `source` `VARCHAR(32) NOT NULL DEFAULT 'auto'` (`auto` | `agent_tool` | `manual`)
  - `source_conversation_id` `UUID NULL REFERENCES conversations(id) ON DELETE SET NULL`
  - `embedding` `VECTOR(EMBEDDING_DIMENSIONS) NULL` (HNSW/IVFFlat cosine index)
  - `created_at` `TIMESTAMPTZ NOT NULL DEFAULT NOW()`
  - `updated_at` `TIMESTAMPTZ NOT NULL DEFAULT NOW()`
- `background_jobs` (Postgres-backed async queue for memory extraction & one-off tasks)
  - `id` `UUID PK`
  - `job_type` `VARCHAR(64) NOT NULL` (`extract_memories` | `run_schedule`)
  - `payload` `JSONB NOT NULL DEFAULT '{}'`
  - `status` `VARCHAR(24) NOT NULL DEFAULT 'pending'` (`pending` | `running` | `done` | `failed`)
  - `run_after` `TIMESTAMPTZ NOT NULL DEFAULT NOW()` (indexed)
  - `attempts` `INTEGER NOT NULL DEFAULT 0`
  - `last_error` `TEXT NULL`
  - `created_at` `TIMESTAMPTZ NOT NULL DEFAULT NOW()`
  - `finished_at` `TIMESTAMPTZ NULL`

### Milestone 5 — Proactive Scheduled Tasks & Notifications
- `scheduled_jobs`
  - `id` `UUID PK`
  - `name` `VARCHAR(160) NOT NULL`
  - `prompt` `TEXT NOT NULL` (instruction executed by the LangGraph agent)
  - `cron_expr` `VARCHAR(100) NOT NULL` (5-field cron evaluated in `APP_TIMEZONE`)
  - `timezone` `VARCHAR(64) NOT NULL DEFAULT 'UTC'`
  - `enabled` `BOOLEAN NOT NULL DEFAULT TRUE`
  - `next_run_at` `TIMESTAMPTZ NULL` (indexed)
  - `last_run_at` `TIMESTAMPTZ NULL`
  - `created_at` `TIMESTAMPTZ NOT NULL DEFAULT NOW()`
  - `updated_at` `TIMESTAMPTZ NOT NULL DEFAULT NOW()`
- `scheduled_job_runs`
  - `id` `UUID PK`
  - `job_id` `UUID NOT NULL REFERENCES scheduled_jobs(id) ON DELETE CASCADE` (indexed)
  - `conversation_id` `UUID NULL REFERENCES conversations(id) ON DELETE SET NULL`
  - `status` `VARCHAR(24) NOT NULL` (`running` | `succeeded` | `failed`)
  - `summary` `TEXT NULL`
  - `error` `TEXT NULL`
  - `started_at` `TIMESTAMPTZ NOT NULL DEFAULT NOW()`
  - `finished_at` `TIMESTAMPTZ NULL`
- `notifications`
  - `id` `UUID PK`
  - `kind` `VARCHAR(32) NOT NULL` (`reminder` | `schedule` | `system`)
  - `title` `VARCHAR(255) NOT NULL`
  - `body` `TEXT NOT NULL`
  - `conversation_id` `UUID NULL REFERENCES conversations(id) ON DELETE SET NULL`
  - `read_at` `TIMESTAMPTZ NULL` (indexed)
  - `created_at` `TIMESTAMPTZ NOT NULL DEFAULT NOW()`

---

## Milestones Breakdown

### Milestone 0 — Project Skeleton & Docker Compose Stack *(Completed)*
- [x] Initialize Git repository, `.gitignore`, `.env.example`, `DESIGN.md`, `README.md`.
- [x] Scaffold FastAPI backend (`uv`, SQLAlchemy 2 async + `psycopg3`, Alembic, `pgvector`).
- [x] Scaffold standalone Postgres-backed worker with heartbeat & hot reload (`watchfiles`).
- [x] Scaffold React + TypeScript + Vite + Tailwind CSS multi-view shell with `/api` proxy.
- [x] Configure `docker-compose.yml` (`postgres`, `searxng`, `backend`, `worker`, `frontend`).
- [x] Verify end-to-end health check, SSE stream, SearXNG JSON search, and frontend build.

---

### Milestone 1 — Conversations, LangGraph Runtime & Streaming Chat *(Completed)*
**Goal**: End-to-end multi-turn conversational chat backed by LangGraph `AsyncPostgresSaver`, provider-agnostic LLMs, and SSE streaming in the React UI.

#### Backend
1. **Dependencies** (`backend/pyproject.toml`):
   - Add `langchain-openai`, `langchain-anthropic`, `langchain-google-genai`, `langchain-ollama`.
2. **Database & Migration** (`0002_conversations.py`):
   - Add `Conversation` and `Message` ORM models + Alembic migration.
3. **Provider-Agnostic LLM Factory** (`backend/app/agent/llm.py`):
   - Dispatch on `LLM_PROVIDER`: `openai`, `anthropic`, `google_genai`, `ollama`, and `mock` (deterministic streaming fake model for tests/offline verification).
   - Clear configuration errors when required API keys are missing.
4. **LangGraph Agent Runtime** (`backend/app/agent/graph.py`):
   - Lifespan-managed `AsyncConnectionPool` (`autocommit=True`, `prepare_threshold=0`) + `AsyncPostgresSaver` with `await checkpointer.setup()`.
   - `StateGraph(MessagesState)` with `agent` node (injects system prompt + current date/time in `APP_TIMEZONE`), `ToolNode`, and `tools_condition`.
   - Streaming helper using `graph.astream(..., stream_mode=["messages", "updates"])` yielding normalized events: `message_start`, `token`, `tool_start`, `tool_end`, `title_updated`, `done`, `error`.
5. **Conversations & Chat API** (`backend/app/api/routes/conversations.py`):
   - `GET /api/conversations` — list threads ordered by `updated_at DESC`.
   - `POST /api/conversations` — create thread.
   - `GET /api/conversations/{id}` — thread metadata + ordered messages with tool traces.
   - `PATCH /api/conversations/{id}` — rename thread.
   - `DELETE /api/conversations/{id}` — delete thread + purge LangGraph checkpoints (`adelete_thread`).
   - `POST /api/conversations/{id}/messages` — persist user message, stream LangGraph SSE turn, persist assistant message + tool traces, auto-title new conversations from first turn.

#### Frontend
1. Install `react-markdown` + `remark-gfm` for rich Markdown rendering (code blocks, tables, lists, links).
2. Add typed conversations client and `fetch` + `ReadableStream` SSE parser with `AbortController` support in `frontend/src/lib/api.ts`.
3. Build `frontend/src/components/ChatView.tsx`:
   - Thread sidebar (New Chat, thread selection, inline rename, delete).
   - Streaming message timeline with Markdown rendering and collapsible tool-call trace cards (ready for M2–M4 tools).
   - Multi-line composer (Enter to send, Shift+Enter newline, Stop button during streaming, clear error display).
4. Keep stack connectivity status cleanly accessible via a compact status indicator/modal in the left rail so Chat gets full viewport space.

#### Verification
- Automated `pytest` suite (`backend/tests/`) covering health, conversation CRUD, and multi-turn streaming chat with LangGraph `AsyncPostgresSaver` persistence.
- Live `curl` SSE test + `npm run build` typecheck inside Docker Compose.

---

### Milestone 2 — Personal Notes, Tasks, and Reminders *(Completed)*
**Goal**: Full personal productivity store in Postgres manageable by both the user in the UI and the LangGraph agent via tools.

#### Backend
- Alembic migration `0003_notes_tasks_reminders.py` for `notes`, `tasks`, `reminders`.
- REST endpoints:
  - `/api/notes` (`GET` with search/tag filter, `POST`, `PATCH /{id}`, `DELETE /{id}`)
  - `/api/tasks` (`GET` with status/priority filter, `POST`, `PATCH /{id}`, `DELETE /{id}`)
  - `/api/reminders` (`GET`, `POST`, `PATCH /{id}`, `DELETE /{id}`)
- LangGraph tools (`backend/app/agent/tools/productivity.py`):
  - `create_note`, `search_notes`, `update_note`, `delete_note`
  - `create_task`, `list_tasks`, `update_task`, `complete_task`, `delete_task`
  - `create_reminder`, `list_reminders`, `cancel_reminder`
- Bind tools into the LangGraph runtime so the agent can organize notes, tasks, and reminders naturally in chat.

#### Frontend
- Build `NotesTasksView.tsx`:
  - Tabbed or split view for **Notes** (Markdown editor, tags, pin toggle, search), **Tasks** (status toggles, priority badges, due dates, filters), and **Reminders** (upcoming/past reminders, quick create & dismiss).
- Verify agent-created items appear immediately in the UI and tool calls show cleanly in Chat.

---

### Milestone 3 — Web Search & URL Fetching Research Tools *(Completed)*
**Goal**: Self-hosted web research powered by SearXNG and safe local webpage extraction.

#### Backend
- Add `trafilatura` (and `beautifulsoup4` / `lxml` if needed) to `backend/pyproject.toml`.
- `backend/app/agent/tools/web.py`:
  - `web_search(query, num_results=5, categories=...)`: queries internal `SEARXNG_URL/search?format=json`, returns clean title/url/snippet list.
  - `fetch_url(url, max_chars=12000)`: SSRF-protected `httpx` client (blocks loopback, link-local, RFC1918 private IPs, non-http/https schemes, excessive redirects/response sizes) + `trafilatura` main-content extraction.
- Register web tools in the LangGraph toolset.

#### Frontend
- Enhance collapsible tool-call trace cards in `ChatView.tsx` to render search results (clickable links/snippets) and fetched URL metadata cleanly.

#### Verification
- Unit tests for SSRF IP/scheme blocking + SearXNG response parsing + live Docker test against `searxng:8080`.

---

### Milestone 4 — Hybrid Long-Term Personal Memory (`pgvector` + Structured Facts) *(Completed)*
**Goal**: Persistent cross-conversation personal memory with semantic recall, background auto-extraction, explicit agent tools, and a Memories management UI.

#### Backend
- Alembic migration `0004_memories_and_jobs.py` for `memories` (using `pgvector` `Vector(EMBEDDING_DIMENSIONS)`) and `background_jobs`.
- Provider-agnostic embedding factory (`backend/app/agent/embeddings.py`): supports `openai`, `google_genai`, `ollama`, and `mock` (deterministic vector for tests).
- Memory service (`backend/app/services/memory.py`):
  - Semantic cosine similarity search + structured profile/high-importance memory fetch.
  - Pre-turn context injection into the LangGraph `agent` node (top-K relevant memories + pinned profile facts).
- Explicit agent tools (`backend/app/agent/tools/memory.py`):
  - `save_memory`, `search_memory`, `update_memory`, `forget_memory`.
- Post-turn background extraction:
  - Enqueue an `extract_memories` job in `background_jobs` after each assistant turn.
  - Worker claims jobs via `SELECT ... FOR UPDATE SKIP LOCKED`, runs structured LLM fact/preference extraction, deduplicates/upserts into `memories` with embeddings.
- REST API (`/api/memories`): list, filter by category, semantic search, create manually, edit content/category/importance, delete.

#### Frontend
- Build `MemoriesView.tsx`: inspect all stored memories, filter by category/source, semantic search bar, inline edit, add manual memory, and delete.

---

### Milestone 5 — Proactive Scheduled Tasks, Due Reminders & Live Notifications *(Completed)*
**Goal**: Autonomous cron-based agent runs (e.g., daily briefings), reminder firing, live SSE notification delivery, and run history.

#### Backend
- Add `croniter` to `backend/pyproject.toml`.
- Alembic migration `0005_schedules_and_notifications.py` for `scheduled_jobs`, `scheduled_job_runs`, and `notifications`.
- Worker scheduler loop (`backend/app/worker/scheduler.py`):
  - Evaluates due `scheduled_jobs` (`next_run_at <= NOW()`), locks via `FOR UPDATE SKIP LOCKED`, creates a linked `Conversation(source="schedule")`, executes the LangGraph agent with the job prompt, records `ScheduledJobRun`, computes next `next_run_at` in job timezone, creates a `Notification`, and executes `SELECT pg_notify('agent_events', payload)`.
  - Polls due `reminders` (`status='pending' AND remind_at <= NOW()`), marks them `fired`, creates a `Notification`, and emits `pg_notify('agent_events', payload)`.
- Live SSE bridge (`backend/app/api/routes/health.py` / `events.py`):
  - Dedicated Postgres `LISTEN agent_events` listener broadcasting new notifications and run completions to all connected `/api/events` SSE clients.
- REST APIs:
  - `/api/schedules` (CRUD, toggle enable/disable, `POST /{id}/run` manual trigger, `GET /{id}/runs` run logs)
  - `/api/notifications` (`GET`, `PATCH /{id}/read`, `POST /read-all`)
- Agent tools (`backend/app/agent/tools/schedules.py`): `create_schedule`, `list_schedules`, `toggle_schedule`, `delete_schedule`.

#### Frontend
- Build `SchedulesView.tsx`: create/edit cron schedules with human-readable next-run preview, enable/disable toggle, "Run now" button, run history log with deep links into the generated conversation thread.
- Build `NotificationsView.tsx` + unread badge on left nav rail: live updates via `/api/events` SSE, mark read / mark all read, jump directly to linked chat thread, optional Browser Notifications API opt-in toggle.

---

### Milestone 6 — Image Generation via Puter.js & Local Conversation Artifacts *(Completed)*
**Goal**: Generate images via a dedicated Node.js 24 Puter.js Docker container, download and store them locally per conversation under `backend/artifacts/<conversation_id>/`, expose download/serving endpoints, and display generated images inline in Chat.

#### Services & Infrastructure
- Add `puter/` Node.js 24 service (`@heyputer/puter.js`) to `docker-compose.yml` on internal port `3001` (`GET /health`, `POST /txt2img`) authenticated via `PUTER_AUTH_TOKEN` (or `PUTER_API_KEY`).
- Create `backend/artifacts/` local storage directory (gitignored except `.gitkeep`, persisted on host via `./backend:/app`).

#### Backend
- Alembic migration `0006_artifacts.py` adding the `artifacts` metadata table (`id`, `conversation_id`, `kind`, `filename`, `relative_path`, `mime_type`, `size_bytes`, `prompt`, `model`, `created_at`).
- `backend/app/api/routes/artifacts.py`:
  - `GET /api/artifacts` (list, filter by `conversation_id`)
  - `GET /api/artifacts/{id}` (inline file serving with path-traversal protection)
  - `GET /api/artifacts/{id}/download` (`Content-Disposition: attachment`)
  - `DELETE /api/artifacts/{id}` (removes DB row + local file)
- Clean up local `backend/artifacts/<conversation_id>/` folder on conversation deletion.
- `backend/app/agent/tools/images.py`: `generate_image(prompt, model, quality, aspect_ratio)` LangGraph tool calling `puter:3001/txt2img`, saving image bytes locally, inserting `Artifact`, and returning `/api/artifacts/{id}` + Markdown embed snippet.
- Add `puter` service status to `GET /api/health`.

#### Frontend
- Render `generate_image` tool outputs inline in `ChatView.tsx` (image preview, open full-size, direct download button) and style Markdown `<img>` elements cleanly.

---

### Milestone 7 — Text-to-Audio (TTS) via Google GenAI API *(Completed)*
**Goal**: Add speech synthesis using the official `google-genai` SDK (`gemini-2.5-flash-preview-tts` / prebuilt voices), wrap PCM audio into browser-playable `.wav` files stored locally under `backend/artifacts/<conversation_id>/`, persist `Artifact(kind="audio")` metadata, and render an inline audio player + download button in Chat.

#### Backend
- Add `GENAI_TTS_MODEL` (default `gemini-2.5-flash-preview-tts`), `GENAI_TTS_VOICE` (default `Kore`), and `GEMINI_API_KEY` fallback alongside `GOOGLE_API_KEY` in `config.py`.
- `backend/app/agent/tools/audio.py`: `text_to_audio(text, voice, style, model)` LangGraph tool calling `google-genai` with `response_modalities=["AUDIO"]` and `SpeechConfig`/`PrebuiltVoiceConfig`, converting 24kHz 16-bit mono PCM into `.wav` via stdlib `wave`, saving locally per conversation, and registering an `Artifact(kind="audio")` row.
- Register `AUDIO_TOOLS` in `backend/app/agent/tools/__init__.py`.

#### Frontend
- Render `text_to_audio` tool outputs inline in `ChatView.tsx` with an HTML5 `<audio controls>` player, voice/duration/model badges, and direct download button.

---

## Testing & Quality Strategy
- **Backend tests (`pytest` + `pytest-asyncio`)**: Run inside Docker against Postgres (`docker compose exec -T backend pytest`) using the deterministic `mock` LLM/embedding providers for fast, zero-cost, flake-free CI verification.
- **Linting & Types**: `ruff check` on backend; `tsc -b && vite build` on frontend.
- **End-to-End Smoke Verification**: At the close of every milestone, verify live containers, migrations (`alembic upgrade head`), API endpoints, SSE streams, and UI build.
