from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession, async_sessionmaker
from sqlalchemy.orm import DeclarativeBase
from config import settings


class Base(DeclarativeBase):
    pass


engine = create_async_engine(
    settings.DATABASE_URL,
    echo=False,
    connect_args=(
        {"timeout": 90}
        if settings.DATABASE_URL.startswith("sqlite+aiosqlite:")
        else {"server_settings": {"idle_in_transaction_session_timeout": "300000"}}
    ),
)
if engine.dialect.name == "sqlite":
    from sqlalchemy import event
    from sqlalchemy.dialects.postgresql import JSONB, UUID
    from sqlalchemy.ext.compiler import compiles

    @compiles(JSONB, "sqlite")
    def sqlite_json(*args, **kwargs):
        return "JSON"

    @compiles(UUID, "sqlite")
    def sqlite_uuid(*args, **kwargs):
        return "CHAR(32)"

    @event.listens_for(engine.sync_engine, "connect")
    def configure_sqlite(connection, _):
        cursor = connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.execute("PRAGMA trusted_schema=OFF")
        cursor.execute("PRAGMA busy_timeout=90000")
        cursor.close()


async_session_maker = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)


async def get_db():
    async with async_session_maker() as session:
        yield session
