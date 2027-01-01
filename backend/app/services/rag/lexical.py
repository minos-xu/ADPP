"""One tokenizer for indexing and retrieval. No dictionary downloads."""

import re
import unicodedata

from sqlalchemy import text

TOKEN = re.compile(r"[a-z0-9]+(?:[._+-][a-z0-9]+)*|[\u3400-\u9fff]+")
STOP = frozenset(
    "如何 什么 哪些 文档 具体 分别 论文 以及 请问 以及 多少 一个 the and for what how does are is of in a".split()
)


def terms(value: str) -> list[str]:
    result = []
    for word in TOKEN.findall(unicodedata.normalize("NFKC", value).casefold()):
        if word[0].isascii():
            result.append(word[:128])
        elif len(word) == 1:
            result.append(word)
        else:
            result.extend(word[i : i + 2] for i in range(len(word) - 1))
    return [w for w in result if w not in STOP]


def query_text(value: str) -> str:
    # Only tokenizer output reaches websearch, never raw operators from users.
    return " OR ".join('"' + x + '"' for x in list(dict.fromkeys(terms(value)))[:64])


def backfill(engine, size=128):
    total = 0
    while True:
        with engine.begin() as cx:
            rows = cx.execute(
                text(
                    "SELECT id,content FROM document_chunk WHERE search_tsv IS NULL "
                    "ORDER BY id LIMIT :n FOR UPDATE SKIP LOCKED"
                ),
                {"n": size},
            ).all()
            if not rows:
                break
            cx.execute(
                text(
                    "UPDATE document_chunk SET search_tsv=to_tsvector('simple',:s) WHERE id=:id"
                ),
                [{"id": row.id, "s": " ".join(terms(row.content))} for row in rows],
            )
            total += len(rows)
    with engine.connect() as cx:
        if cx.scalar(
            text("SELECT count(*) FROM document_chunk WHERE search_tsv IS NULL")
        ):
            raise RuntimeError(
                "Locked rows remain. Run backfill again before switching readers."
            )
    return total


if __name__ == "__main__":
    from app.core.db import engine

    print("backfilled", backfill(engine))
