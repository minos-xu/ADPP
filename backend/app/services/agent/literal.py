"""Bounded, case-sensitive scan of the authorized canonical corpus."""

from dataclasses import dataclass, field
from time import monotonic

from sqlalchemy import func
from sqlmodel import col, select

from app.models import Document, DocumentText
from app.note_schemas import AnchorDraft
from app.services.agent.state import AgentBudget, Evidence
from app.services.agent.tools import AuthorizedScope, DocumentTools
from app.services.anchors import resolve_anchor
from app.services.document_access import document_read_filter


@dataclass
class LiteralScan:
    evidence: list[Evidence] = field(default_factory=list)
    limits: set[str] = field(default_factory=set)
    scanned: int = 0


def scan_literal(
    tools: DocumentTools,
    scope: AuthorizedScope,
    query: str,
    budget: AgentBudget,
    deadline: float,
) -> LiteralScan:
    result = LiteralScan()
    chars = 0
    if scope.eligible_count != len(scope.ids):
        result.limits.add("scope_document_limit")
    authorized = (
        col(Document.id).in_(scope.ids),
        document_read_filter(scope.actor_id, scope.mode),
    )
    with tools.read_session(repeatable=True) as session:
        metadata = session.exec(
            select(
                Document.id, col(DocumentText.text_status), col(DocumentText.truncated)
            )
            .outerjoin(DocumentText, col(Document.id) == col(DocumentText.document_id))
            .where(*authorized)
        ).all()
        result.scanned = sum(status == "ready" for _, status, _ in metadata)
        if len(metadata) != len(scope.ids) or result.scanned != len(metadata):
            result.limits.add("snapshot_unavailable")
        if any(truncated for _, _, truncated in metadata):
            result.limits.add("snapshot_truncated")
        rows = session.exec(
            select(Document, DocumentText)
            .join(DocumentText, col(Document.id) == col(DocumentText.document_id))
            .where(
                *authorized,
                col(DocumentText.text_status) == "ready",
                func.strpos(col(DocumentText.canonical_text), query) > 0,
            )
            .order_by(col(Document.id))
            .limit(budget.max_evidence + 1)
        ).all()
        for doc, snapshot in rows:
            text = snapshot.canonical_text
            offset = text.find(query)
            segment_index = 0
            while offset >= 0:
                if monotonic() >= deadline:
                    result.limits.add("time_budget")
                    return result
                if (
                    len(result.evidence) >= budget.max_evidence
                    or chars + len(query) > budget.max_evidence_chars
                ):
                    result.limits.add("evidence_budget")
                    return result
                end = offset + len(query)
                while (
                    segment_index < len(snapshot.segments_json)
                    and int(snapshot.segments_json[segment_index]["end"]) <= offset
                ):
                    segment_index += 1
                segment = (
                    snapshot.segments_json[segment_index]
                    if segment_index < len(snapshot.segments_json)
                    else None
                )
                item = tools.make_evidence(
                    doc, snapshot, text[offset:end], "keyword", resolve_location=False
                )
                if (
                    segment
                    and int(segment["start"]) <= offset
                    and end <= int(segment["end"])
                ):
                    start = int(segment["start"])
                    anchor = resolve_anchor(
                        snapshot,
                        AnchorDraft(
                            text_revision=snapshot.text_revision,
                            segment_id=str(segment["id"]),
                            start=offset - start,
                            end=end - start,
                            quote=query,
                        ),
                    )
                    if anchor.position:
                        location = item["citation"].location
                        item["citation"].location = location.model_copy(
                            update={
                                "anchor": anchor,
                                "source_locator": anchor.position,
                                "page_number": anchor.position.page,
                                "segment_id": anchor.segment_id,
                                "location_precision": "exact",
                            }
                        )
                result.evidence.append(item)
                chars += len(query)
                offset = text.find(query, offset + 1)
    return result
