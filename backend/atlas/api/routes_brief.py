"""POST /brief: what a new integration should cover, from the other platforms."""

from fastapi import APIRouter, HTTPException

from atlas.agent.brief import Brief, build_brief
from atlas.agent.tools import NothingFound, ToolError
from atlas.api.schemas import BriefRequest

router = APIRouter()


@router.post("/brief")
def brief_route(body: BriefRequest) -> Brief:
    try:
        return build_brief(body.product.strip(), body.platform.strip())
    except NothingFound as e:
        raise HTTPException(404, str(e)) from None
    except ToolError as e:
        raise HTTPException(422, str(e)) from None
