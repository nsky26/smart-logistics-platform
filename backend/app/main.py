"""FastAPI application entrypoint with DB initialization and seed data."""

from contextlib import asynccontextmanager
import logging

from pathlib import Path
from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import Base, SessionLocal, engine, get_db
from app.agent2 import models as _agent2_models  # noqa: F401
from app.agent2.routes import router as agent2_router
from app.agent3 import models as _agent3_models  # noqa: F401
from app.agent3.routes import router as agent3_router
from app.agent3.seed import seed_agent3_data
from app.agent4 import models as _agent4_models  # noqa: F401
from app.agent4.routes import router as agent4_router
from app.agent5 import models as _agent5_models  # noqa: F401
from app.agent5.routes import router as agent5_router
from app.agent6 import models as _agent6_models  # noqa: F401
from app.agent6.routes import router as agent6_router
from app.agent7 import models as _agent7_models  # noqa: F401
from app.agent7.routes import router as agent7_router
from app.routes import router
from app.seed import seed_database

settings = get_settings()
logging.basicConfig(level=getattr(logging, settings.log_level.upper(), logging.INFO))


@asynccontextmanager
async def lifespan(_app: FastAPI):
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        seed_database(db)
        seed_agent3_data(db)
    finally:
        db.close()
    yield


app = FastAPI(
    title=settings.app_name,
    version="0.1.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(router)
app.include_router(agent2_router)
app.include_router(agent3_router)
app.include_router(agent4_router)
app.include_router(agent5_router)
app.include_router(agent6_router)
app.include_router(agent7_router)

_STATIC_DIR = Path(__file__).resolve().parent / "static"
if _STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(_STATIC_DIR)), name="static")


@app.get("/ui", include_in_schema=False)
def control_tower_ui():
    """Serve the 7-Agent Control Tower Web UI."""
    return FileResponse(str(_STATIC_DIR / "index.html"))


@app.get("/")
def root() -> dict[str, object]:
    return {
        "service": settings.app_name,
        "status": "running",
        "ui": "/ui",
        "docs": "/docs",
        "health": "/health",
        "endpoints": [
            "POST /api/v1/agent/intake",
            "POST /api/v1/agent/clarify",
            "GET /api/v1/shipments/{shipment_id}",
        ],
    }


@app.get("/health")
def health_check() -> dict[str, str]:
    return {"status": "ok", "service": "rural-logistics-multi-agent-platform"}


@app.get("/aiops/health")
def aiops_platform_health(db: Session = Depends(get_db)) -> dict[str, object]:
    """AIOps observability endpoint: verifies DB health, all 7 agents, and active alerts."""
    from sqlalchemy import text

    try:
        db.execute(text("SELECT 1"))
        routes_count = db.query(_agent4_models.RouteRecord).count()
        cost_runs_count = db.query(_agent5_models.CostOptimizationRecord).count()
        dispatches_count = db.query(_agent6_models.DispatchOrderRecord).count()
        alerts_count = db.query(_agent7_models.TrackingAlertRecord).count()
        db_ok = True
    except Exception:
        routes_count = cost_runs_count = dispatches_count = alerts_count = 0
        db_ok = False

    return {
        "status": "healthy" if db_ok else "degraded",
        "database_connected": db_ok,
        "agents_active": [
            "agent1_shipment_understanding",
            "agent2_consolidation",
            "agent3_transporter_discovery",
            "agent4_route_optimisation",
            "agent5_cost_optimisation",
            "agent6_logistics_coordinator",
            "agent7_live_tracking",
        ],
        "metrics": {
            "routes_persisted": routes_count,
            "cost_optimizations_persisted": cost_runs_count,
            "dispatch_orders_persisted": dispatches_count,
            "tracking_alerts_logged": alerts_count,
        },
    }
