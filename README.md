# Personal Agent

A self-hosted personal AI agent web application built with FastAPI, LangGraph, Postgres (`pgvector`), SearXNG, and React + Vite + Tailwind CSS, running entirely in Docker Compose.

See [DESIGN.md](./DESIGN.md) for architecture decisions and the feature roadmap.

## Quickstart

1. Copy the example environment file:
   ```bash
   cp .env.example .env
   ```
2. Start the full development stack:
   ```bash
   docker compose up --build
   ```
   To also run the Expo mobile dev server (`android` profile):
   ```bash
   docker compose --profile android up --build
   ```
   Or start only the Expo mobile service:
   ```bash
   docker compose --profile android up --build mobile
   ```
3. Open the app:
   - **Frontend**: http://localhost:5173 (or `FRONTEND_PORT`)
   - **Mobile (Expo / Metro, `--profile android`)**: http://localhost:8081 (or `MOBILE_PORT`)
   - **Swagger UI (API Docs)**: http://localhost:8000/docs (or `API_PORT`)
   - **ReDoc**: http://localhost:8000/redoc
   - **OpenAPI Schema (JSON)**: http://localhost:8000/openapi.json
   - **Postgres**: `localhost:5432` (or `POSTGRES_PORT`)

> If port `8000` is already in use on your machine, set `API_PORT=8001` in `.env`. The Vite dev server proxies `/api` directly to the internal `backend` container so the UI works automatically regardless of `API_PORT`.
> When connecting a physical Android device to the Expo dev server over Wi-Fi, set `REACT_NATIVE_PACKAGER_HOSTNAME=<your-host-lan-ip>` in `.env` so the QR code and Metro manifest point to your host machine instead of the internal Docker IP.

## Services

- `postgres` — PostgreSQL 16 with `pgvector`
- `searxng` — Self-hosted search engine (internal only)
- `backend` — FastAPI API server with hot reload + Alembic migrations
- `worker` — Background worker backed by Postgres
- `frontend` — React + TypeScript + Vite + Tailwind CSS dev server
- `mobile` (`android` profile) — Expo / Metro dev server for the app in `mobile/expo`
