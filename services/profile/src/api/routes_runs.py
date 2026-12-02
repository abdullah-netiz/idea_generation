from fastapi import APIRouter, Depends, status

from contracts import RunStatus

from ..schemas import RunCreate, RunPatch
from ..services.runs_service import RunsService
from .deps import get_runs_service

router = APIRouter(tags=["runs"])


@router.post("/runs", response_model=RunStatus, status_code=status.HTTP_201_CREATED)
async def create_run(body: RunCreate, svc: RunsService = Depends(get_runs_service)) -> RunStatus:
    return await svc.create(body)


@router.get("/runs/{run_id}", response_model=RunStatus)
async def get_run(run_id: str, svc: RunsService = Depends(get_runs_service)) -> RunStatus:
    return await svc.get(run_id)


@router.patch("/runs/{run_id}", response_model=RunStatus)
async def patch_run(
    run_id: str, body: RunPatch, svc: RunsService = Depends(get_runs_service)
) -> RunStatus:
    return await svc.patch(run_id, body)
