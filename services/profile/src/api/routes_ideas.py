"""Ideas, idea versions, stored verdicts and side-by-side comparison."""

from fastapi import APIRouter, Depends, Query, status

from contracts import Idea, IdeaCreate, IdeaVersion, IdeaVersionCreate, Verdict

from ..schemas import CompareOut, IdeaWithVersion, VerdictCreated
from ..services.ideas_service import IdeasService
from ..services.verdicts_service import VerdictsService
from .deps import get_ideas_service, get_verdicts_service

router = APIRouter(tags=["ideas"])


@router.post("/ideas", response_model=IdeaWithVersion, status_code=status.HTTP_201_CREATED)
async def create_idea(
    body: IdeaCreate, svc: IdeasService = Depends(get_ideas_service)
) -> IdeaWithVersion:
    return await svc.create(body)


@router.get("/ideas", response_model=list[Idea])
async def list_ideas(
    user_id: str = Query(min_length=1), svc: IdeasService = Depends(get_ideas_service)
) -> list[Idea]:
    return await svc.list_for_user(user_id)


@router.get("/ideas/{idea_id}", response_model=IdeaWithVersion)
async def get_idea(idea_id: str, svc: IdeasService = Depends(get_ideas_service)) -> IdeaWithVersion:
    return await svc.get(idea_id)


@router.post(
    "/ideas/{idea_id}/versions", response_model=IdeaVersion, status_code=status.HTTP_201_CREATED
)
async def add_version(
    idea_id: str, body: IdeaVersionCreate, svc: IdeasService = Depends(get_ideas_service)
) -> IdeaVersion:
    return await svc.add_version(idea_id, body)


@router.get("/ideas/{idea_id}/versions", response_model=list[IdeaVersion])
async def list_versions(
    idea_id: str, svc: IdeasService = Depends(get_ideas_service)
) -> list[IdeaVersion]:
    return await svc.list_versions(idea_id)


@router.get("/ideas/{idea_id}/versions/{version}", response_model=IdeaVersion)
async def get_version(
    idea_id: str, version: int, svc: IdeasService = Depends(get_ideas_service)
) -> IdeaVersion:
    return await svc.get_version(idea_id, version)


@router.get("/ideas/{idea_id}/verdicts", response_model=list[Verdict])
async def idea_verdicts(
    idea_id: str, svc: VerdictsService = Depends(get_verdicts_service)
) -> list[Verdict]:
    return await svc.for_idea(idea_id)


@router.get("/compare", response_model=CompareOut)
async def compare(
    a: str = Query(min_length=1),
    b: str = Query(min_length=1),
    svc: VerdictsService = Depends(get_verdicts_service),
) -> CompareOut:
    return await svc.compare(a, b)


@router.post("/verdicts", response_model=VerdictCreated, status_code=status.HTTP_201_CREATED)
async def save_verdict(
    body: Verdict, svc: VerdictsService = Depends(get_verdicts_service)
) -> VerdictCreated:
    return VerdictCreated(id=await svc.save(body))


@router.get("/verdicts/by-version/{idea_id}/{version}", response_model=Verdict)
async def verdict_by_version(
    idea_id: str, version: int, svc: VerdictsService = Depends(get_verdicts_service)
) -> Verdict:
    return await svc.by_version(idea_id, version)
