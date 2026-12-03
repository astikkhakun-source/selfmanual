import logging
from contextlib import asynccontextmanager
from fastapi import FastAPI
from sqlalchemy import text
from src.api.routes import router as api_router
from src.core.config import settings
from src.db.base import engine, Base
from src.db import models as _models  # noqa: F401 - register ORM models for create_all

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s"
)
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    try:
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
    except Exception as init_err:
        logger.error(f"Startup DB create_all warning: {init_err}")

    if not settings.SUPABASE_DATABASE_URL.startswith("sqlite"):
        try:
            async with engine.begin() as conn:
                await conn.execute(
                    text("ALTER TABLE payments ALTER COLUMN payment_method TYPE VARCHAR(255);")
                )
        except Exception as mig_err:
            logger.info(f"Payment column migration note: {mig_err}")
    yield


app = FastAPI(
    title="SelfCode V1.3 Backend",
    description="Психометрический бэкенд и API вебхуков",
    version="1.3.0",
    lifespan=lifespan,
)

app.include_router(api_router)


@app.get("/")
async def root():
    return {
        "title": "SelfCode V1.3",
        "status": "running",
        "docs": "/docs"
    }

