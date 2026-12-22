import logging
from collections.abc import Awaitable, Callable
from typing import TypeVar

from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine, async_sessionmaker
from sqlalchemy.orm import DeclarativeBase
from app.config import get_settings

logger = logging.getLogger(__name__)

T = TypeVar("T")


async def _register_vector_codec(conn):
    """Register pgvector's vector type codec with asyncpg.

    Without this, asyncpg doesn't know how to serialize/deserialize
    the 'vector' column type and will reject Python lists or strings.
    """
    await conn.set_type_codec(
        "vector",
        encoder=lambda v: v if isinstance(v, str) else "[" + ",".join(str(float(x)) for x in v) + "]",
        decoder=lambda v: [float(x) for x in v[1:-1].split(",")] if v else [],
        format="text",
        schema="public",
    )


class Base(DeclarativeBase):
    pass


engine = None
async_session_factory = None


def init_db():
    global engine, async_session_factory
    settings = get_settings()
    db_url = settings.database_url

    if not db_url:
        logger.warning("DATABASE_URL not set — database features will be unavailable")
        return

    # Convert postgres:// to postgresql+asyncpg://
    if db_url.startswith("postgres://"):
        db_url = db_url.replace("postgres://", "postgresql+asyncpg://", 1)
    elif db_url.startswith("postgresql://"):
        db_url = db_url.replace("postgresql://", "postgresql+asyncpg://", 1)

    engine = create_async_engine(db_url, echo=settings.debug)

    # Register pgvector codec on each new asyncpg connection so the driver
    # can serialize Python lists as vector values (needed for INSERT/query).
    @event.listens_for(engine.sync_engine, "connect")
    def _on_connect(dbapi_connection, connection_record):
        dbapi_connection.run_async(_register_vector_codec)

    async_session_factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    logger.info("Database connection initialized")


def _require_factory():
    if async_session_factory is None:
        init_db()
    if async_session_factory is None:
        raise RuntimeError("Database not configured. Set DATABASE_URL in .env")
    return async_session_factory


async def get_db() -> AsyncSession:
    async with _require_factory()() as session:
        yield session


async def run_in_own_session(fn: Callable[[AsyncSession], Awaitable[T]]) -> T:
    """Run `fn(session)` on a fresh session of its own.

    WHY THIS EXISTS: an AsyncSession wraps ONE asyncpg connection, and a Postgres
    connection can only run one query at a time. When several coroutines that
    share a session are run with asyncio.gather(), their queries interleave on
    that single connection and asyncpg raises
        "cannot perform operation: another operation is in progress".
    That bug made the Buffett Scorecard fail on first load (cold cache → several
    concurrent cache writes) and silently dropped sections from the AI context.

    Use this for each branch of an asyncio.gather() that touches the DB, so each
    branch gets its own connection from the pool and they can truly run in
    parallel. Safe because cache writes (set_cached_data) commit themselves.

        a, b = await asyncio.gather(
            run_in_own_session(lambda s: get_key_metrics(s, ticker)),
            run_in_own_session(lambda s: get_growth_metrics(s, ticker)),
        )
    """
    async with _require_factory()() as session:
        return await fn(session)
