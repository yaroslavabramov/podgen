import os

from alembic import context
from sqlalchemy import create_engine, pool

from podgen.runtime_config import runtime_value

config = context.config
url = (
    runtime_value("PODGEN_DATABASE_URL")
    if os.environ.get("PODGEN_DATABASE_URL_FILE") or os.environ.get("PODGEN_DATABASE_URL")
    else config.get_main_option("sqlalchemy.url")
)
if context.is_offline_mode():
    context.configure(url=url, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()
else:
    engine = create_engine(url, poolclass=pool.NullPool, hide_parameters=True)
    with engine.connect() as connection:
        context.configure(connection=connection)
        with context.begin_transaction():
            context.run_migrations()
