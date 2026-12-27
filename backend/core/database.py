from __future__ import annotations

import logging
from typing import AsyncGenerator

from sqlalchemy import text, inspect
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase

from core.config import get_settings

logger = logging.getLogger(__name__)
settings = get_settings()

engine = create_async_engine(
    settings.database_url,
    echo=False,
    connect_args={"check_same_thread": False} if "sqlite" in settings.database_url else {},
    pool_pre_ping=True,
    pool_recycle=3600,
)
async_session = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


# Import ORM models so SQLAlchemy metadata includes them before creating tables.
from models import orm  # noqa: E402, F401


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    async with async_session() as session:
        yield session


async def init_db():
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        # Additive migration for existing installations. Legacy runs remain admin-only.
        columns = await conn.run_sync(lambda c: {x["name"] for x in inspect(c).get_columns("pipelines")})
        for name, sql_type in (
            ("owner", "VARCHAR(256)"),
            ("base_branch", "VARCHAR(256)"),
            ("base_sha", "VARCHAR(64)"),
            ("demo", "BOOLEAN DEFAULT 0"),
            ("draft_pr", "BOOLEAN DEFAULT 0"),
        ):
            if name not in columns:
                await conn.execute(text(f"ALTER TABLE pipelines ADD COLUMN {name} {sql_type}"))
        # Historical 'merged' meant only that a PR had been created.
        if "owner" not in columns:
            await conn.execute(text("UPDATE pipelines SET status = 'pr_created' WHERE status = 'merged'"))
        # Drop any previously persisted GitHub tokens from pipeline rows.
        if "github_token" in columns:
            await conn.execute(text("UPDATE pipelines SET github_token = NULL WHERE github_token IS NOT NULL"))


async def check_db_health() -> bool:
    """Check if the database connection is alive."""
    try:
        async with async_session() as session:
            await session.execute(text("SELECT 1"))
        return True
    except Exception as e:
        logger.error("Database health check failed: %s", e)
        return False