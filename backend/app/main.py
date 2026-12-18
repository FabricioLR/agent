from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from app.agent.graph import AgentRuntime
from app.agent.tools import get_default_tools
from app.api.openapi import OPENAPI_DESCRIPTION, OPENAPI_TAGS, SWAGGER_UI_PARAMETERS
from app.api.routes.artifacts import router as artifacts_router
from app.api.routes.conversations import router as conversations_router
from app.api.routes.health import router as health_router
from app.api.routes.memories import router as memories_router
from app.api.routes.notes import router as notes_router
from app.api.routes.notifications import router as notifications_router
from app.api.routes.reminders import router as reminders_router
from app.api.routes.schedules import router as schedules_router
from app.api.routes.tasks import router as tasks_router
from app.config import get_settings
from app.db.session import engine
from app.services.events import EventBroadcaster

settings = get_settings()


class RootResponse(BaseModel):
    name: str = Field(
        description="Configured display name of the personal agent.",
        examples=["Personal Agent"],
    )
    status: str = Field(
        description="High-level server status.",
        examples=["running"],
    )
    docs: str = Field(
        description="Relative URL to the interactive Swagger UI documentation.",
        examples=["/docs"],
    )


@asynccontextmanager
async def lifespan(app: FastAPI):
    runtime = AgentRuntime(
        database_url=settings.database_url,
        tools=get_default_tools(),
    )
    broadcaster = EventBroadcaster(database_url=settings.database_url)
    await runtime.start()
    await broadcaster.start()
    app.state.agent_runtime = runtime
    app.state.event_broadcaster = broadcaster
    try:
        yield
    finally:
        await broadcaster.stop()
        await runtime.stop()
        await engine.dispose()


app = FastAPI(
    title=settings.agent_name,
    description=OPENAPI_DESCRIPTION,
    version="1.0.0",
    openapi_tags=OPENAPI_TAGS,
    docs_url="/docs",
    redoc_url="/redoc",
    openapi_url="/openapi.json",
    swagger_ui_parameters=SWAGGER_UI_PARAMETERS,
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(health_router, prefix="/api")
app.include_router(artifacts_router, prefix="/api")
app.include_router(conversations_router, prefix="/api")
app.include_router(memories_router, prefix="/api")
app.include_router(notes_router, prefix="/api")
app.include_router(tasks_router, prefix="/api")
app.include_router(reminders_router, prefix="/api")
app.include_router(schedules_router, prefix="/api")
app.include_router(notifications_router, prefix="/api")


@app.get(
    "/",
    tags=["system"],
    response_model=RootResponse,
    summary="Service metadata",
    description="Returns basic service identity, running status, and the path to Swagger UI docs.",
)
async def root() -> RootResponse:
    return RootResponse(name=settings.agent_name, status="running", docs="/docs")
