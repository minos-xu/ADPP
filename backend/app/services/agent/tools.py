"""Read-only tools bound to a frozen scope and the live Phase 1 ACL."""

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Literal, cast
from urllib.parse import quote
from uuid import UUID, uuid4

from sqlalchemy import func
from sqlalchemy import select as sql_select
from sqlalchemy.engine import Engine
from sqlmodel import Session, col, select
from sqlmodel.sql.expression import Select

from app.models import Document, DocumentChunk, DocumentText
from app.services.agent.schemas import (
    AgentRequest,
    Citation,
    DocumentLocation,
    ExactText,
    GetLocation,
    HybridSearch,
    KeywordSearch,
    ListDocuments,
    ReadSection,
    Scope,
    SemanticSearch,
    ToolCall,
)
from app.services.agent.state import Evidence
from app.services.anchors import resolve_document_location
from app.services.document_access import DocumentScope, document_read_filter
from app.services.rag.embedding import EmbeddingService
from app.services.rag.retrieval import DocumentScopeError, RetrievalService

EXCERPT_LIMIT = 600


class ScopeDenied(ValueError):
    """A user-custom scope contains an unavailable document."""


ToolErrorCode = Literal[
    "scope_denied", "unknown_evidence", "stale_snapshot", "missing_section"
]


class ToolRejected(ValueError):
    def __init__(self, code: ToolErrorCode) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class AuthorizedScope:
    actor_id: UUID
    mode: DocumentScope
    ids: frozenset[UUID]
    eligible_count: int


@dataclass
class ToolResult:
    evidence: list[Evidence] = field(default_factory=list)
    documents: list[dict[str, object]] = field(default_factory=list)
    limits: set[str] = field(default_factory=set)
    next_offset: int | None = None


class DocumentTools:
    def __init__(self, engine: Engine, embedding: EmbeddingService) -> None:
        self.engine = engine
        self.embedding = embedding
        self.retrieval = RetrievalService(embedding)

    @contextmanager
    def read_session(self, *, repeatable: bool = False) -> Iterator[Session]:
        with Session(self.engine) as session:
            session.connection().exec_driver_sql(
                "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY"
                if repeatable
                else "SET TRANSACTION READ ONLY"
            )
            session.connection().exec_driver_sql(
                "SET LOCAL statement_timeout = '2500ms'"
            )
            yield session

    def authorize(
        self, actor_id: UUID, request: AgentRequest, maximum: int
    ) -> AuthorizedScope:
        mode = (
            DocumentScope.ALL
            if request.scope == Scope.CUSTOM
            else DocumentScope(request.scope.value)
        )
        statement = select(Document.id).where(document_read_filter(actor_id, mode))
        with self.read_session() as session:
            if request.document_ids is not None:
                requested = frozenset(request.document_ids)
                ids = frozenset(
                    session.exec(statement.where(col(Document.id).in_(requested))).all()
                )
                if ids != requested:
                    raise ScopeDenied("One or more documents were not found.")
                return AuthorizedScope(
                    actor_id, mode, frozenset(sorted(ids)[:maximum]), len(ids)
                )
            count = session.exec(
                select(func.count())
                .select_from(Document)
                .where(document_read_filter(actor_id, mode))
            ).one()
            ids = frozenset(
                session.exec(statement.order_by(col(Document.id)).limit(maximum)).all()
            )
        return AuthorizedScope(actor_id, mode, ids, count)

    def index_incomplete(self, scope):
        with self.read_session() as session:
            return (
                session.execute(
                    sql_select(Document.id)
                    .where(
                        col(Document.id).in_(scope.ids),
                        document_read_filter(scope.actor_id, scope.mode),
                        col(Document.rag_index_truncated).is_(True),
                    )
                    .limit(1)
                ).first()
                is not None
            )

    def scope_version(self, scope):
        import hashlib

        with self.read_session() as session:
            rows = session.execute(
                sql_select(
                    Document.id, Document.index_generation, DocumentText.text_revision
                )
                .outerjoin(DocumentText, col(Document.id) == DocumentText.document_id)
                .where(
                    col(Document.id).in_(scope.ids),
                    document_read_filter(scope.actor_id, scope.mode),
                )
                .order_by(col(Document.id))
            ).all()
            return hashlib.sha256(str(rows).encode()).hexdigest()

    def _subset(
        self, scope: AuthorizedScope, ids: list[UUID] | None
    ) -> frozenset[UUID]:
        if ids is None:
            return scope.ids
        requested = frozenset(ids)
        if not requested <= scope.ids:
            raise ToolRejected("scope_denied")
        with self.read_session() as session:
            current = self._readable(session, scope, requested)
        if current != requested:
            raise ToolRejected("scope_denied")
        return requested

    @staticmethod
    def _readable(
        session: Session, scope: AuthorizedScope, ids: frozenset[UUID]
    ) -> frozenset[UUID]:
        result = session.exec(
            select(Document.id).where(
                col(Document.id).in_(ids & scope.ids),
                document_read_filter(scope.actor_id, scope.mode),
            )
        )
        return frozenset(result.all())

    @staticmethod
    def _documents(
        scope: AuthorizedScope, ids: frozenset[UUID]
    ) -> Select[tuple[Document, DocumentText | None]]:
        return cast(
            Select[tuple[Document, DocumentText | None]],
            select(Document, DocumentText)
            .outerjoin(DocumentText, col(Document.id) == col(DocumentText.document_id))
            .where(
                col(Document.id).in_(ids & scope.ids),
                document_read_filter(scope.actor_id, scope.mode),
            ),
        )

    @staticmethod
    def _location(
        doc: Document,
        snapshot: DocumentText | None,
        excerpt: str,
        resolve_location: bool,
    ) -> DocumentLocation:
        anchor = (
            resolve_document_location(snapshot, doc.id, excerpt)
            if resolve_location
            else None
        )
        position = anchor.position if anchor else None
        return DocumentLocation(
            document_id=doc.id,
            filename=doc.filename,
            logical_path=f"library/{doc.visibility}/{doc.id}/{quote(doc.filename, safe='')}",
            visibility=cast(Literal["private", "public"], doc.visibility),
            anchor=anchor,
            text_revision=snapshot.text_revision if snapshot else None,
            segment_id=anchor.segment_id if anchor else None,
            page_number=position.page if position else None,
            source_locator=position,
            location_precision="exact" if position else "document",
        )

    @classmethod
    def make_evidence(
        cls,
        doc: Document,
        snapshot: DocumentText | None,
        excerpt: str,
        method: Literal["semantic", "keyword", "section"],
        *,
        chunk_id: UUID | None = None,
        score: float | None = None,
        resolve_location: bool = True,
    ) -> Evidence:
        excerpt = excerpt[:EXCERPT_LIMIT].strip()
        return Evidence(
            citation=Citation(
                evidence_id=uuid4(),
                chunk_id=chunk_id,
                excerpt=excerpt,
                retrieval_method=method,
                relevance_score=score,
                location=cls._location(doc, snapshot, excerpt, resolve_location),
            ),
            revision=snapshot.text_revision if snapshot else None,
            generation=doc.index_generation if chunk_id is not None else None,
        )

    def execute(
        self, scope: AuthorizedScope, call: ToolCall, catalog: list[Evidence]
    ) -> ToolResult:
        if isinstance(call, ListDocuments):
            return self._list(scope, call)
        if isinstance(call, HybridSearch):
            from app.services.agent.hybrid import hybrid_search

            return hybrid_search(
                self, scope, call.query, call.keywords, call.document_ids, call.top_k
            )
        if isinstance(call, ExactText):
            return self._keyword(scope, call)
        if isinstance(call, SemanticSearch):
            return self._semantic(scope, call)
        if isinstance(call, KeywordSearch):
            return self._keyword(scope, call)
        if isinstance(call, ReadSection):
            return self._section(scope, call)
        return self._locate(scope, call, catalog)

    def _list(self, scope: AuthorizedScope, call: ListDocuments) -> ToolResult:
        with self.read_session() as session:
            rows = (
                session.execute(
                    sql_select(
                        col(Document.id).label("document_id"),
                        col(Document.filename),
                        col(Document.visibility),
                        col(Document.status),
                        col(Document.rag_index_status).label("index_status"),
                        col(DocumentText.page_count),
                        col(DocumentText.text_revision),
                        func.jsonb_extract_path_text(
                            col(DocumentText.segments_json),
                            "0",
                            "id",
                        ).label("first_segment_id"),
                    )
                    .select_from(Document)
                    .outerjoin(
                        DocumentText, col(Document.id) == col(DocumentText.document_id)
                    )
                    .where(
                        col(Document.id).in_(scope.ids),
                        document_read_filter(scope.actor_id, scope.mode),
                    )
                    .order_by(col(Document.id))
                    .offset(call.offset)
                    .limit(call.limit + 1)
                )
                .mappings()
                .all()
            )
            has_next = len(rows) > call.limit
            return ToolResult(
                documents=[dict(row) for row in rows[: call.limit]],
                limits={"document_page"} if has_next else set(),
                next_offset=call.offset + call.limit if has_next else None,
            )

    def _semantic(self, scope: AuthorizedScope, call: SemanticSearch) -> ToolResult:
        ids = self._subset(scope, call.document_ids)
        if not ids:
            return ToolResult()
        query_vector = self.embedding.embed_query(call.query)
        try:
            with self.read_session() as session:
                hits = self.retrieval.search_chunks(
                    session,
                    scope.actor_id,
                    call.query,
                    sorted(ids),
                    call.top_k + 1,
                    scope=scope.mode,
                    query_vector=query_vector,
                )
                docs = {
                    doc.id: (doc, snap)
                    for doc, snap in session.exec(
                        self._documents(
                            scope, frozenset(source.document_id for _, source in hits)
                        )
                    ).all()
                }
                evidence = []
                for chunk_id, source in hits[: call.top_k]:
                    pair = docs.get(source.document_id)
                    if pair is None:
                        continue
                    doc, snapshot = pair
                    if source.text_revision is not None and (
                        snapshot is None
                        or snapshot.text_revision != source.text_revision
                    ):
                        continue
                    evidence.append(
                        self.make_evidence(
                            doc,
                            snapshot,
                            source.excerpt,
                            "semantic",
                            chunk_id=chunk_id,
                            score=source.retrieval_score,
                        )
                    )
        except DocumentScopeError:
            raise ToolRejected("scope_denied") from None
        return ToolResult(
            evidence, limits={"semantic_top_k"} if len(hits) > call.top_k else set()
        )

    def _keyword(self, scope: AuthorizedScope, call: KeywordSearch) -> ToolResult:
        ids = self._subset(scope, call.document_ids)
        match = func.strpos(
            func.lower(col(DocumentText.canonical_text)), func.lower(call.query)
        )
        with self.read_session() as session:
            rows = session.execute(
                sql_select(Document, DocumentText, match)
                .join(DocumentText, col(Document.id) == col(DocumentText.document_id))
                .where(
                    col(Document.id).in_(ids),
                    document_read_filter(scope.actor_id, scope.mode),
                    col(DocumentText.text_status) == "ready",
                    match > 0,
                )
                .order_by(col(Document.id))
                .limit(call.top_k + 1)
            ).all()
            evidence = []
            limits = {"keyword_top_k"} if len(rows) > call.top_k else set()
            for doc, snapshot, position in rows[: call.top_k]:
                end = position - 1 + len(call.query)
                start = position - 1
                if snapshot.canonical_text[start:end].lower() != call.query.lower():
                    continue
                for segment in snapshot.segments_json:
                    left, right = int(segment["start"]), int(segment["end"])
                    if left <= start and end <= right:
                        start = max(
                            left, start - min(80, EXCERPT_LIMIT - len(call.query))
                        )
                        end = min(right, start + EXCERPT_LIMIT)
                        break
                excerpt = snapshot.canonical_text[start:end]
                evidence.append(self.make_evidence(doc, snapshot, excerpt, "keyword"))
                if snapshot.truncated:
                    limits.add("snapshot_truncated")
        return ToolResult(evidence, limits=limits)

    def _section(self, scope: AuthorizedScope, call: ReadSection) -> ToolResult:
        ids = self._subset(scope, [call.document_id])
        with self.read_session() as session:
            row = session.exec(self._documents(scope, ids)).first()
            if row is None:
                raise ToolRejected("scope_denied")
            doc, snapshot = row
            if (
                snapshot is None
                or snapshot.text_status != "ready"
                or snapshot.text_revision != call.text_revision
            ):
                raise ToolRejected("stale_snapshot")
            for segment in snapshot.segments_json:
                if segment["id"] == call.segment_id:
                    start, end = int(segment["start"]), int(segment["end"])
                    excerpt = snapshot.canonical_text[
                        start : min(end, start + EXCERPT_LIMIT)
                    ]
                    if excerpt.strip():
                        limits = (
                            {"section_text"} if end - start > EXCERPT_LIMIT else set()
                        )
                        return ToolResult(
                            [self.make_evidence(doc, snapshot, excerpt, "section")],
                            limits=limits,
                        )
                    break
        raise ToolRejected("missing_section")

    def _locate(
        self,
        scope: AuthorizedScope,
        call: GetLocation,
        catalog: list[Evidence],
    ) -> ToolResult:
        for evidence in catalog:
            citation = evidence["citation"]
            if (
                call.evidence_id is not None
                and call.evidence_id == citation.evidence_id
                or call.chunk_id is not None
                and call.chunk_id == citation.chunk_id
            ):
                if self.still_valid(scope, [evidence], set()):
                    return ToolResult([evidence])
                raise ToolRejected("stale_snapshot")
        raise ToolRejected("unknown_evidence")

    def refine_citations(
        self,
        scope: AuthorizedScope,
        citations: list[Citation],
        catalog: list[Evidence] | None = None,
    ) -> list[Citation] | None:
        windows = {
            e["citation"].evidence_id: e["window"]
            for e in catalog or []
            if "window" in e
        }
        ids = frozenset(citation.location.document_id for citation in citations)
        with self.read_session(repeatable=True) as session:
            current = {
                doc.id: (doc, snapshot)
                for doc, snapshot in session.exec(self._documents(scope, ids))
            }
            if current.keys() != ids:
                return None
            refined = []
            for citation in citations:
                doc, snapshot = current[citation.location.document_id]
                if (
                    snapshot.text_revision if snapshot else None
                ) != citation.location.text_revision:
                    return None
                anchor = citation.location.anchor
                if anchor is not None and anchor.quote == citation.excerpt:
                    refined.append(citation)
                else:
                    location = self._location(doc, snapshot, citation.excerpt, True)
                    if citation.evidence_id in windows and snapshot:
                        from app.services.agent.hybrid import refine_window

                        location = refine_window(
                            location, snapshot, citation, windows[citation.evidence_id]
                        )
                    refined.append(citation.model_copy(update={"location": location}))
            return refined

    def still_valid(
        self,
        scope: AuthorizedScope,
        catalog: list[Evidence],
        seen: set[UUID],
    ) -> bool:
        ids = frozenset(
            seen | {item["citation"].location.document_id for item in catalog}
        )
        if not ids:
            return True
        with self.read_session() as session:
            if self._readable(session, scope, ids) != ids:
                return False
            doc_versions = {
                doc_id: (visibility, filename, generation, revision, status)
                for doc_id, visibility, filename, generation, revision, status in session.execute(
                    sql_select(
                        col(Document.id),
                        col(Document.visibility),
                        col(Document.filename),
                        col(Document.index_generation),
                        col(DocumentText.text_revision),
                        col(Document.rag_index_status),
                    )
                    .outerjoin(
                        DocumentText, col(Document.id) == col(DocumentText.document_id)
                    )
                    .where(
                        col(Document.id).in_(ids),
                        document_read_filter(scope.actor_id, scope.mode),
                    )
                )
            }
            chunk_ids = {
                item["citation"].chunk_id
                for item in catalog
                if item["citation"].chunk_id
            }
            chunks = (
                dict(
                    session.exec(
                        select(DocumentChunk.id, DocumentChunk.content)
                        .join(
                            Document, col(Document.id) == col(DocumentChunk.document_id)
                        )
                        .where(
                            col(DocumentChunk.id).in_(chunk_ids),
                            col(DocumentChunk.document_id).in_(ids),
                            col(DocumentChunk.owner_id) == col(Document.owner_id),
                            document_read_filter(scope.actor_id, scope.mode),
                        )
                    ).all()
                )
                if chunk_ids
                else {}
            )
            window_docs = {
                x["citation"].location.document_id for x in catalog if "window" in x
            }
            texts = (
                dict(
                    session.execute(
                        sql_select(
                            DocumentText.document_id, DocumentText.canonical_text
                        ).where(col(DocumentText.document_id).in_(window_docs))
                    ).all()
                )
                if window_docs
                else {}
            )
            for item in catalog:
                citation = item["citation"]
                location = citation.location
                current = doc_versions.get(location.document_id)
                if current is None:
                    return False
                visibility, filename, generation, revision, status = current
                if (
                    filename != location.filename
                    or revision != item["revision"]
                    or not (location.logical_path.startswith(f"library/{visibility}/"))
                ):
                    return False
                if citation.chunk_id is not None and (
                    generation != item["generation"]
                    or status != "ready"
                    or citation.chunk_id not in chunks
                    or (
                        citation.excerpt
                        != texts.get(location.document_id, "")[slice(*item["window"])]
                        or chunks[citation.chunk_id] not in citation.excerpt
                        if "window" in item
                        else citation.excerpt not in chunks[citation.chunk_id]
                    )
                ):
                    return False
            return self._readable(session, scope, ids) == ids
