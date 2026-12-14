import re
from uuid import UUID

from sqlmodel import Session

from app.core.config import settings
from app.services.document_access import DocumentScope
from app.services.llm import LLMError, complete_json
from app.services.rag.embedding import EmbeddingError, EmbeddingService
from app.services.rag.prompt_builder import SYSTEM_PROMPT, build_prompt
from app.services.rag.retrieval import RetrievalService, validate_document_scope
from app.services.rag.schemas import AnswerDraft, QueryRequest, QueryResult
from app.services.release_policy import model_actor

INSUFFICIENT = "根据已索引的文档资料，暂时无法回答这个问题。"


def answer_question(
    session: Session, owner_id: UUID, request: QueryRequest
) -> QueryResult:
    if settings.RAG_EMBEDDING_BACKEND == "disabled":
        raise EmbeddingError("Embedding is not configured.")

    scope = request.scope
    if scope is None:
        scope = (
            DocumentScope.PRIVATE if request.document_ids is None else DocumentScope.ALL
        )

    matches = RetrievalService(EmbeddingService()).search(
        session,
        owner_id,
        request.question,
        request.document_ids,
        request.top_k or settings.RAG_TOP_K,
        scope=scope,
    )
    prompt, citations = build_prompt(request.question, matches)
    if not citations:
        return QueryResult(answer=INSUFFICIENT, sources=[])
    evidence_ids = {source.document_id for source in citations}
    validate_document_scope(session, owner_id, scope, evidence_ids)
    session.rollback()  # Return the read connection while awaiting the provider.
    with model_actor(owner_id, "rag:answer"):
        response, _ = complete_json(SYSTEM_PROMPT, prompt, AnswerDraft)
    # An answer can depend on any supplied excerpt, including uncited excerpts.
    validate_document_scope(session, owner_id, scope, evidence_ids)
    if not response.citations:
        return QueryResult(answer=INSUFFICIENT, sources=[])
    cited = set(response.citations)
    inline = {
        int(number) for number in re.findall(r"\[([0-9]{1,3})\]", response.answer)
    }
    if inline != cited or not cited.issubset({source.citation for source in citations}):
        raise LLMError("Model returned invalid source citations.")
    return QueryResult(
        answer=response.answer,
        sources=[source for source in citations if source.citation in cited],
    )
