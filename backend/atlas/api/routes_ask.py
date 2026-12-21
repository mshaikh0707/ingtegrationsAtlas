"""POST /ask: a question answered with sources."""

from fastapi import APIRouter, HTTPException

from atlas.agent.loop import ask
from atlas.api.schemas import AskRequest, AskResponse

router = APIRouter()


@router.post("/ask")
def ask_route(body: AskRequest) -> AskResponse:
    question = body.question.strip()
    if not question:
        raise HTTPException(422, "The question is empty.")
    result = ask(question, body.session_id)
    return AskResponse(
        answer=result.answer, citations=result.citations, run_id=result.run_id, usage=result.usage
    )
