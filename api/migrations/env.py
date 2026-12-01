from alembic import context
from sqlalchemy import create_engine
from sqlalchemy.pool import NullPool

from plott_telemetry.config import Settings
from plott_telemetry.db.models import Base


def run_migrations() -> None:
    config = context.config
    database_url = config.attributes.get("database_url") or Settings().database_url
    if context.is_offline_mode():
        context.configure(url=database_url, target_metadata=Base.metadata, literal_binds=True)
        with context.begin_transaction():
            context.run_migrations()
        return

    engine = create_engine(
        database_url, poolclass=NullPool, connect_args={"options": "-c timezone=UTC"}
    )
    try:
        with engine.connect() as connection:
            context.configure(connection=connection, target_metadata=Base.metadata)
            with context.begin_transaction():
                context.run_migrations()
    finally:
        engine.dispose()


run_migrations()
