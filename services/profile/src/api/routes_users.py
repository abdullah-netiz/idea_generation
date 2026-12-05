from fastapi import APIRouter, Depends, HTTPException, status

from ..schemas import Credentials, UserOut, VerifyIn, VerifyOut
from ..services.users_service import UsersService
from .deps import get_users_service

router = APIRouter(tags=["users"])


@router.post("/users", response_model=UserOut, status_code=status.HTTP_201_CREATED)
async def register(body: Credentials, svc: UsersService = Depends(get_users_service)) -> UserOut:
    return await svc.register(body.email, body.password)


@router.post("/users/verify", response_model=VerifyOut)
async def verify(body: VerifyIn, svc: UsersService = Depends(get_users_service)) -> VerifyOut:
    user_id = await svc.verify(body.email, body.password)
    if user_id is None:
        raise HTTPException(status_code=401, detail="invalid email or password")
    return VerifyOut(user_id=user_id)
