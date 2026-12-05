"""Student profiles. Every PUT bumps profile_version (it is part of every verdict cache key)."""

from contracts import ProfileUpdate, StudentProfile

from ..repositories.errors import MissingReferenceError
from ..repositories.interfaces import ProfilesRepository, UsersRepository
from .errors import NotFoundError


class ProfilesService:
    def __init__(self, profiles: ProfilesRepository, users: UsersRepository) -> None:
        self.profiles = profiles
        self.users = users

    async def get(self, user_id: str) -> StudentProfile:
        profile = await self.profiles.get(user_id)
        if profile is None:
            raise NotFoundError(f"no profile for user {user_id}")
        return profile

    async def update(self, user_id: str, body: ProfileUpdate) -> StudentProfile:
        if await self.users.get_by_id(user_id) is None:
            raise NotFoundError(f"user {user_id} not found")
        current = await self.profiles.get(user_id)
        version = current.profile_version + 1 if current else 1
        profile = StudentProfile(user_id=user_id, profile_version=version, **body.model_dump())
        try:
            return await self.profiles.save(profile)
        except MissingReferenceError as e:
            raise NotFoundError(f"user {user_id} not found") from e
