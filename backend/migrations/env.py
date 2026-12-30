import os

from alembic import context
from sqlalchemy import create_engine

from app.database import Base

# Migrations run as the schema owner; the API connects as a less privileged role.
url = os.environ.get("MIGRATION_DATABASE_URL") or os.environ["DATABASE_URL"]
url = url.replace("+asyncpg", "+psycopg").replace("+aiosqlite", "")
engine = create_engine(url)
with engine.connect() as connection:
    context.configure(connection=connection, target_metadata=Base.metadata)
    with context.begin_transaction():
        context.run_migrations()
