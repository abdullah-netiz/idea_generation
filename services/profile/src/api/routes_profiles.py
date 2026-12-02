from fastapi import APIRouter, Depends

from contracts import ProfileUpdate, StudentProfile

from ..services.profiles_service import ProfilesService
from .deps import get_profiles_service

router = APIRouter(tags=["profiles"])


@router.get("/profiles/{user_id}", response_model=StudentProfile)
async def get_profile(
    user_id: str, svc: ProfilesService = Depends(get_profiles_service)
) -> StudentProfile:
    return await svc.get(user_id)


@router.put("/profiles/{user_id}", response_model=StudentProfile)
async def put_profile(
    user_id: str, body: ProfileUpdate, svc: ProfilesService = Depends(get_profiles_service)
) -> StudentProfile:
    return await svc.update(user_id, body)
