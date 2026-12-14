"""Evidence catalog, bounded prompt projection and quoted-claim validation."""

import json
from uuid import UUID

from app.services.agent.schemas import AnswerDraft, Citation
from app.services.agent.state import AgentBudget, AgentState, Evidence


def merge_evidence(
    catalog: list[Evidence],
    incoming: list[Evidence],
    budget: AgentBudget,
) -> tuple[list[Evidence], bool]:
    result = list(catalog)

    def key(item: Evidence) -> tuple[UUID, str | None, str | None, str]:
        citation = item["citation"]
        location = citation.location
        return (
            location.document_id,
            location.segment_id,
            item["revision"],
            citation.excerpt,
        )

    keys = {key(item) for item in catalog}
    chars = sum(len(item["citation"].excerpt) for item in catalog)
    truncated = False
    for item in incoming:
        match = key(item)
        citation = item["citation"]
        if match in keys or not citation.excerpt:
            continue
        if (
            len(result) >= budget.max_evidence
            or chars + len(citation.excerpt) > budget.max_evidence_chars
        ):
            truncated = True
            continue
        result.append(item)
        keys.add(match)
        chars += len(citation.excerpt)
    return result, truncated


def bounded_feedback(
    entries: list[dict[str, object]],
) -> tuple[list[dict[str, object]], bool]:
    feedback: list[dict[str, object]] = []
    remaining = 4_000
    clipped = False
    for entry in entries:
        header = {key: value for key, value in entry.items() if key != "documents"}
        encoded = json.dumps(header, ensure_ascii=False, default=str)
        if len(encoded) > remaining:
            return feedback, True
        row: dict[str, object] = json.loads(encoded)
        remaining -= len(encoded)
        documents = entry.get("documents")
        if isinstance(documents, list):
            selected = []
            for document in documents:
                encoded = json.dumps(document, ensure_ascii=False, default=str)
                if len(encoded) > remaining:
                    clipped = True
                    break
                selected.append(json.loads(encoded))
                remaining -= len(encoded)
            row["documents"] = selected
        feedback.append(row)
    return feedback, clipped


def model_input(state: AgentState, *, planning: bool) -> dict[str, object]:
    sources = []
    for evidence in state["evidence"]:
        citation = evidence["citation"]
        row: dict[str, object] = {
            "evidence_id": str(citation.evidence_id),
            "excerpt": citation.excerpt,
        }
        if planning:
            location = citation.location
            row.update(
                document_id=str(location.document_id),
                filename=location.filename,
                segment_id=location.segment_id,
                text_revision=location.text_revision,
                chunk_id=str(citation.chunk_id) if citation.chunk_id else None,
                method=citation.retrieval_method,
            )
        sources.append(row)
    data: dict[str, object] = {
        "mode": state["mode"],
        "query": state["query"],
        "evidence": sources,
    }
    if planning:
        data["last_tool_results"] = state["feedback"]
        data["retrieval_round"] = state["retrieval_round"]
    return data


def validate_claims(
    draft: AnswerDraft, catalog: list[Evidence]
) -> tuple[str, list[Citation]] | None:
    """Publish only quotes observed in the referenced authorized evidence."""
    sources = {item["citation"].evidence_id: item["citation"] for item in catalog}
    answer, citations = [], []
    for claim in draft.claims:
        source = sources.get(claim.evidence_id)
        if (
            source is None
            or claim.quote not in source.excerpt
            or not any(character.isalnum() for character in claim.quote)
        ):
            return None
        citation = source.model_copy(update={"excerpt": claim.quote})
        if citation not in citations:
            citations.append(citation)
            answer.append(claim.quote)
    return ("\n".join(answer), citations) if citations else None
