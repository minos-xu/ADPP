#!/usr/bin/env bash
# Run the unchanged official tests in a separate PostgreSQL database.
set -euo pipefail
cd "$(dirname "$0")/.."

uv run --locked --package app python - "$@" <<'PYTHON'
import os
import subprocess
import sys

import psycopg
from psycopg import sql

from app.core.config import settings

# The official session fixture deletes User and Item rows at teardown.
# Derive a separate database so it cannot clear the development tables.
if settings.ENVIRONMENT != "local" or settings.POSTGRES_SERVER not in {"127.0.0.1", "localhost"}:
    raise SystemExit("Use the local PostgreSQL instance for the test suite.")
if not settings.POSTGRES_DB or settings.POSTGRES_DB.endswith("_mvp_test"):
    raise SystemExit("Provide a development database name first.")
test_database = f"{settings.POSTGRES_DB}_mvp_test"
test_marker = "adpp:isolated-test-database"
if len(test_database.encode()) > 63:
    raise SystemExit("Test database name exceeds PostgreSQL's 63-byte limit")
with psycopg.connect(
    host=settings.POSTGRES_SERVER,
    port=settings.POSTGRES_PORT,
    user=settings.POSTGRES_USER,
    password=settings.POSTGRES_PASSWORD,
    dbname="postgres",
    autocommit=True,
) as connection:
    marker = connection.execute(
        "SELECT shobj_description(oid, 'pg_database') FROM pg_database WHERE datname = %s",
        (test_database,),
    ).fetchone()
    if marker is None:
        name = sql.Identifier(test_database)
        connection.execute(sql.SQL("CREATE DATABASE {}").format(name))
        connection.execute(
            sql.SQL("COMMENT ON DATABASE {} IS {}").format(name, sql.Literal(test_marker))
        )
    elif marker != (test_marker,):
        raise SystemExit("The existing test database is not marked for ADPP tests.")
environment = {**os.environ, "POSTGRES_DB": test_database}
print(f"Official tests use isolated database: {test_database}", flush=True)
subprocess.run(["alembic", "upgrade", "head"], env=environment, check=True)
subprocess.run(
    ["bash", "scripts/tests-start.sh", *sys.argv[1:]],
    env=environment,
    check=True,
)
PYTHON
