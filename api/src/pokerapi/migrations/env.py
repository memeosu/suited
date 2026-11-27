"""Alembic environment. The app passes its own connection; the CLI reads DATABASE_URL."""

from alembic import context

from pokerapi.db import Base, make_engine
from pokerapi.settings import Settings


def _run(connection) -> None:
    context.configure(connection=connection, target_metadata=Base.metadata)
    with context.begin_transaction():
        context.run_migrations()


connection = context.config.attributes.get("connection")
if connection is not None:
    _run(connection)
else:
    with make_engine(Settings.from_env().database_url).begin() as cli_connection:
        _run(cli_connection)
