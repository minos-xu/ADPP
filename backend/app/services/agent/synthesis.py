"""Ground synthesis in exact source quotes, then review claim support."""

import re
from dataclasses import dataclass
from uuid import UUID

from pydantic import ValidationError

from app.services.agent.planner import ModelOutputError
from app.services.agent.schemas import (
    AnalysisDraft,
    Citation,
    SearchClaim,
    SupportReview,
    SynthesisDraft,
)
from app.services.agent.state import Evidence

NUMBER = re.compile(r"(?<![0-9.])\d+(?:[.,]\d+)?%?")


@dataclass
class SupportedDraft:
    claim: AnalysisDraft
    sources: list[Citation]


def prepare_claims(raw: str, catalog: list[Evidence]) -> list[SupportedDraft]:
    draft = SynthesisDraft.model_validate_json(raw)
    sources = {item["citation"].evidence_id: item["citation"] for item in catalog}
    prepared = []
    for candidate in draft.claims:
        references = []
        for ref in candidate.references:
            citation = sources.get(ref.evidence_id)
            if (
                citation is None
                or ref.quote not in citation.excerpt
                or not any(c.isalnum() for c in ref.quote)
            ):
                break
            references.append(citation.model_copy(update={"excerpt": ref.quote}))
        if len(references) != len(candidate.references):
            continue
        numbers = set(NUMBER.findall(" ".join(ref.excerpt for ref in references)))
        if set(NUMBER.findall(candidate.text)) <= numbers:
            prepared.append(SupportedDraft(candidate, references))
    return prepared


def review_input(query: str, candidates: list[SupportedDraft]) -> dict[str, object]:
    return {
        "query": query,
        "claims": [
            {
                "number": number,
                "text": item.claim.text,
                "kind": item.claim.kind,
                "evidence": [source.excerpt for source in item.sources],
            }
            for number, item in enumerate(candidates, 1)
        ],
    }


def reviewed_claims(
    raw: str,
    candidates: list[SupportedDraft],
    catalog: list[Evidence],
) -> tuple[list[SearchClaim], list[Citation]]:
    try:
        approved = set(SupportReview.model_validate_json(raw).approved)
    except ValidationError as error:
        raise ModelOutputError("Malformed evidence review.") from error
    if any(index > len(candidates) for index in approved):
        raise ModelOutputError("Invalid claim selection.")
    claims: list[SearchClaim] = []
    citations: dict[UUID, Citation] = {}
    originals = {item["citation"].evidence_id: item["citation"] for item in catalog}
    for index, item in enumerate(candidates, 1):
        if index not in approved:
            continue
        claims.append(
            SearchClaim(
                text=item.claim.text,
                kind=item.claim.kind,
                evidence_ids=list(
                    dict.fromkeys(source.evidence_id for source in item.sources)
                ),
            )
        )
        for source in item.sources:
            existing = citations.get(source.evidence_id)
            if existing is None:
                citations[source.evidence_id] = source
            elif existing.excerpt != source.excerpt:
                citations[source.evidence_id] = originals[source.evidence_id]
    return claims, list(citations.values())
