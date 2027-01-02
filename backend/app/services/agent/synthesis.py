"""Ground synthesis in exact source quotes, then review claim support."""

import re
import logging
from app.services.agent.quote_match import original_span
log = logging.getLogger(__name__)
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


def prepare_claims(raw: str, catalog: list[Evidence], reasons: list[str] | None = None) -> list[SupportedDraft]:
    reasons = [] if reasons is None else reasons
    draft = SynthesisDraft.model_validate_json(raw)
    sources = {item["citation"].evidence_id: item["citation"] for item in catalog}
    prepared = []
    if not draft.claims:
        reasons.append("empty_claims")
    for candidate in draft.claims:
        references = []
        for ref in candidate.references:
            citation = sources.get(ref.evidence_id)
            if citation is None:
                reasons.append("unknown_evidence")
                break
            exact = original_span(citation.excerpt, ref.quote,
                                  citation.location.filename.lower().endswith(".pdf"))
            if exact is None:
                reasons.append("quote_mismatch")
                break
            if exact != ref.quote:
                log.info("citation_normalized")
            references.append(citation.model_copy(update={"excerpt": exact}))
        if len(references) != len(candidate.references):
            continue
        numbers = set(NUMBER.findall(" ".join(ref.excerpt for ref in references)))
        if set(NUMBER.findall(candidate.text)) <= numbers:
            prepared.append(SupportedDraft(candidate, references))
        else:
            reasons.append("number_mismatch")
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
