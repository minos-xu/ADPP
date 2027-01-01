"""Import only sanitized public records into a fresh, explicitly marked lab DB."""

import json
import sys
from pathlib import Path
from uuid import uuid4

from app.core.db import engine
from app.models import User
from sqlalchemy import text
from sqlmodel import Session


def seed(path):
    snapshot = json.loads(Path(path).read_text())
    assert len(snapshot["document"]) == 14 and len(snapshot["document_chunk"]) == 105
    with Session(engine) as s:
        if s.exec(
            text(
                "SELECT current_database(),shobj_description(oid,'pg_database') FROM pg_database WHERE datname=current_database()"
            )
        ).one() != ("adpp_v1_eval", "adpp:isolated-v1-eval"):
            raise RuntimeError("Not a marked V1 database")
        if s.exec(text("select count(*) from document")).scalar_one():
            raise RuntimeError("Seed requires an empty database")
        actor = User(
            email="eval@example.com", hashed_password="disabled", is_active=True
        )
        s.add(actor)
        s.flush()
        for table in ("document", "document_text", "document_chunk"):
            rows = snapshot[table]
            for r in rows:
                if table == "document":
                    if r["visibility"] != "public":
                        raise ValueError("public only")
                    r["storage_key"] = str(uuid4())
                r["owner_id"] = str(actor.id)
            s.exec(
                text(
                    f"INSERT INTO {table} SELECT * FROM json_populate_recordset(NULL::{table},CAST(:rows AS json))"
                ),
                params={"rows": json.dumps(rows)},
            )
        s.commit()
        print("Public fixture imported", len(snapshot["document_chunk"]))


if __name__ == "__main__":
    seed(sys.argv[1])
