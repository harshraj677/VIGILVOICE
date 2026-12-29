import asyncio

from alembic import context
from sqlalchemy.engine import Connection

from vigilvoice.config import Settings
from vigilvoice.db import make_engine
from vigilvoice.models import Base


def run(connection: Connection) -> None:
    context.configure(connection=connection, target_metadata=Base.metadata)
    with context.begin_transaction():
        context.run_migrations()


async def main() -> None:
    # Tests pass their own database; otherwise MIGRATION_DATABASE_URL.
    url = context.config.attributes.get("url") or Settings().migration_database_url
    engine = make_engine(url)
    async with engine.connect() as connection:
        await connection.run_sync(run)
    await engine.dispose()


asyncio.run(main())
