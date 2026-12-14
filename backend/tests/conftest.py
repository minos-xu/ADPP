from collections.abc import Generator
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlmodel import Session, delete

from app.core.config import settings
from app.core.db import engine, init_db
from app.main import app
from app.models import Document, Item, User
from tests.utils.user import authentication_token_from_email
from tests.utils.utils import get_superuser_token_headers


@pytest.fixture(scope="session", autouse=True)
def db() -> Generator[Session, None, None]:
    if not settings.POSTGRES_DB.endswith("_mvp_test"):
        pytest.exit(
            "Run bash scripts/test-phase1.sh against the dedicated test database.",
            returncode=4,
        )
    with Session(engine) as session:
        marker = session.execute(
            text(
                "SELECT shobj_description(oid, 'pg_database') FROM pg_database "
                "WHERE datname = current_database() AND datname = :name"
            ),
            {"name": settings.POSTGRES_DB},
        ).scalar_one_or_none()
        if marker != "adpp:isolated-test-database":
            pytest.exit("The database is not marked for ADPP tests.", returncode=4)
        init_db(session)
        with patch("emails.Message.send"):
            yield session
        session.rollback()
        statement = delete(Item)
        session.execute(statement)
        session.exec(delete(Document))
        statement = delete(User)
        session.execute(statement)
        session.commit()


@pytest.fixture(scope="module")
def client() -> Generator[TestClient, None, None]:
    with TestClient(app) as c:
        yield c


@pytest.fixture(scope="module")
def superuser_token_headers(client: TestClient) -> dict[str, str]:
    return get_superuser_token_headers(client)


@pytest.fixture(scope="module")
def normal_user_token_headers(client: TestClient, db: Session) -> dict[str, str]:
    return authentication_token_from_email(
        client=client, email=settings.EMAIL_TEST_USER, db=db
    )
