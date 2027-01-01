"""ACL-first, extension-free PostgreSQL retrieval. One snapshot for both ranks."""

from collections import defaultdict
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import REAL, cast, func, select, true
from sqlalchemy.dialects.postgresql import ARRAY
from sqlmodel import col

from app.core.config import settings
from app.models import Document as D
from app.models import DocumentChunk as C
from app.models import DocumentText as T
from app.services.document_access import document_read_filter
from app.services.rag.lexical import query_text


@dataclass(frozen=True)
class Hit:
    id: UUID
    doc: UUID
    revision: str
    segment: str
    start: int
    end: int
    idx: int
    score: float

    @property
    def key(self):
        return self.doc, self.revision, self.segment, self.start, self.end


def fuse(dense, lexical, k=60, weights=(1.0, 1.0)):
    scores = defaultdict(float)
    items = {}
    for ranking, weight in zip((dense, lexical), weights):
        seen = set()
        for i, h in enumerate(ranking, 1):
            if h.key not in seen:
                scores[h.key] += weight / (k + i)
                seen.add(h.key)
                items.setdefault(h.key, h)
    return [
        (items[key], scores[key])
        for key in sorted(scores, key=lambda key: -scores[key])
    ]


def allowed(scope, ids, model_key, dimensions):
    return (
        select(
            C.id,
            C.document_id,
            C.text_revision,
            C.segment_id,
            C.start_offset,
            C.end_offset,
            C.chunk_index,
            C.embedding,
            C.search_tsv,
        )
        .select_from(C)
        .join(D, (col(C.document_id) == D.id) & (col(C.owner_id) == D.owner_id))
        .join(T, col(T.document_id) == D.id)
        .where(
            document_read_filter(scope.actor_id, scope.mode),
            col(C.document_id).in_(scope.ids & ids),
            D.status == "succeeded",
            D.rag_index_status == "ready",
            T.text_status == "ready",
            C.text_revision == col(T.text_revision),
            col(C.segment_id).is_not(None),
            C.embedding_model == model_key,
            func.cardinality(C.embedding) == dimensions,
            func.btrim(C.content) != "",
        )
    )


def ranked(session, scope, ids, model_key, vector, query, pool=20):
    base = allowed(scope, ids, model_key, len(vector))
    a = base.cte("authorized").prefix_with("MATERIALIZED")
    c = a.c
    pairs = (
        func.unnest(c.embedding, cast(vector, ARRAY(REAL())))
        .table_valued("component", "target")
        .render_derived()
    )
    dot = (
        select(func.sum(pairs.c.component * pairs.c.target).label("value"))
        .select_from(pairs)
        .lateral("dot")
    )
    cols = [
        c.id,
        c.document_id,
        c.text_revision,
        c.segment_id,
        c.start_offset,
        c.end_offset,
        c.chunk_index,
    ]
    dense = (
        select(*cols, dot.c.value)
        .select_from(a.join(dot, true()))
        .where(dot.c.value >= settings.RAG_MIN_SCORE)
        .order_by(dot.c.value.desc(), c.id)
        .limit(pool)
    )
    q = func.websearch_to_tsquery("simple", query_text(query))
    # Joining the matching IDs lets PostgreSQL use the GIN index. Only
    # rows materialized under the common ACL may receive a relevance score.
    rank = func.ts_rank_cd(c.search_tsv, q)
    lex = (
        select(*cols, rank)
        .select_from(a.join(C, col(C.id) == c.id))
        .where(col(C.search_tsv).op("@@")(q))
        .order_by(rank.desc(), c.id)
        .limit(pool)
    )
    return tuple([Hit(*row) for row in session.execute(stmt)] for stmt in (dense, lex))


def windows(hits, neighbours):
    """One coalesced source interval per overlapping group, ordered by best hit."""
    items = []
    for h, score in hits:
        left, right = h.start, h.end
        for idx in (h.idx - 1, h.idx + 1):
            row = neighbours.get((h.doc, h.revision, h.segment, idx))
            if row:
                left, right = min(left, row[0]), max(right, row[1])
        # Avoid a transitive merge of an entire document.
        if any(
            p.doc == h.doc
            and p.segment == h.segment
            and p.revision == h.revision
            and l <= h.start
            and h.end <= r
            for p, _, l, r in items
        ):
            continue
        for i, (p, prev, l, r) in enumerate(items):
            if (
                (p.doc, p.revision, p.segment) == (h.doc, h.revision, h.segment)
                and l < right
                and left < r
                and max(right, r) - min(left, l) <= 1600
            ):
                items[i] = (p, prev, min(l, left), max(r, right))
                break
        else:
            items.append((h, score, left, right))
    return items


def refine_window(location, snapshot, citation, window):
    """Prefer the authorized hit window when identical text occurs on multiple pages."""
    from app.note_schemas import AnchorDraft
    from app.services.anchors import resolve_anchor

    start, end = window
    quote = citation.excerpt
    segment = next(
        (s for s in snapshot.segments_json if s["id"] == citation.location.segment_id),
        None,
    )
    if not segment or not (segment["start"] <= start < end <= segment["end"]):
        raise ValueError("Invalid window")
    body = snapshot.canonical_text[start:end]
    at = body.find(quote)
    if at < 0:
        raise ValueError("Unmatched source")
    if body.find(quote, at + 1) >= 0:
        # Ambiguous even in the source window. Retain a document-level link.
        return citation.location
    offset = start + at - segment["start"]
    anchor = resolve_anchor(
        snapshot,
        AnchorDraft(
            text_revision=snapshot.text_revision,
            segment_id=segment["id"],
            start=offset,
            end=offset + len(quote),
            quote=quote,
        ),
    )
    return location.model_copy(
        update=dict(
            anchor=anchor,
            source_locator=anchor.position,
            segment_id=anchor.segment_id,
            page_number=anchor.position.page if anchor.position else None,
            location_precision="exact",
        )
    )


def hybrid_search(
    tools,
    scope,
    query,
    keywords=None,
    doc_ids=None,
    top_k=5,
    *,
    expand=True,
    dense_only=False,
    weights=None,
):
    from app.services.agent.tools import ToolResult

    if weights is None:
        weights = (1.0, settings.ADPP_LEXICAL_WEIGHT)

    ids = tools._subset(scope, doc_ids)
    if not ids:
        return ToolResult()
    vec = tools.embedding.embed_query(query)
    key = tools.embedding.model_key
    with tools.read_session(repeatable=True) as session:
        dense, lex = ranked(
            session, scope, ids, key, vec, " ".join(keywords or [query])
        )
        hits = (
            [(h, h.score) for h in dense]
            if dense_only
            else fuse(dense, lex, weights=weights)
        )[:top_k]
        docs = {
            d.id: (d, t)
            for d, t in session.exec(
                tools._documents(scope, frozenset(h.doc for h, _ in hits))
            )
        }
        near = {}
        if hits and expand:
            a = allowed(scope, ids, key, len(vec)).subquery()
            c = a.c
            query_n = select(
                c.document_id,
                c.text_revision,
                c.segment_id,
                c.chunk_index,
                c.start_offset,
                c.end_offset,
            ).where(
                c.document_id.in_(docs.keys()),
                c.chunk_index.in_({h.idx + j for h, _ in hits for j in (-1, 1)}),
            )
            near = {
                (d, v, s, i): (l, r) for d, v, s, i, l, r in session.execute(query_n)
            }
        out = ToolResult()
        # The retrieval benchmark must score individual chunks, without
        # coalescing two ranked hits that happen to overlap.
        intervals = (
            windows(hits, near)
            if expand
            else [(h, score, h.start, h.end) for h, score in hits]
        )
        for h, score, start, end in intervals:
            d, t = docs[h.doc]
            seg = next((s for s in t.segments_json if s["id"] == h.segment), None)
            if not seg or not (
                seg["start"] <= start <= h.start < h.end <= end <= seg["end"]
            ):
                raise ValueError("invalid source offsets")
            snippet = t.canonical_text[start:end]
            item = tools.make_evidence(
                d,
                t,
                snippet,
                "semantic",
                chunk_id=h.id,
                score=score,
                resolve_location=False,
            )
            item["citation"] = item["citation"].model_copy(
                update={
                    "excerpt": snippet,
                    "location": item["citation"].location.model_copy(
                        update={"segment_id": h.segment}
                    ),
                }
            )
            item["window"] = (start, end)
            out.evidence.append(item)
            if d.rag_index_truncated:
                out.limits.add("index_truncated")
        return out
