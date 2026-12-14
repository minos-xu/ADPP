from fastapi import APIRouter, HTTPException

from app.api.deps import CurrentUser, SessionDep
from app.core.config import settings
from app.services.llm import LLMError, TransientLLMError
from app.services.rag.embedding import EmbeddingError
from app.services.rag.rag_service import answer_question
from app.services.rag.retrieval import DocumentScopeError
from app.services.rag.schemas import QueryRequest, QueryResult
from app.services.release_policy import check_rate

router = APIRouter(prefix="/rag", tags=["rag"])


@router.post("/query", response_model=QueryResult)
def query_rag(
    session: SessionDep, current_user: CurrentUser, request: QueryRequest
) -> QueryResult:
    check_rate(
        "rag",
        str(current_user.id),
        (settings.AGENT_PER_MINUTE, 60),
        (settings.AGENT_PER_DAY, 86400),
    )
    try:
        return answer_question(session, current_user.id, request)
    except DocumentScopeError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except (EmbeddingError, TransientLLMError) as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except LLMError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
