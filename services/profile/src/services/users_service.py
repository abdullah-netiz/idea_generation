"""Registration and credential checks (bcrypt). The gateway (M1) issues JWTs, not M2."""

import asyncio
import logging

import bcrypt

from ..repositories.errors import DuplicateKeyError
from ..repositories.interfaces import UsersRepository
from ..schemas import UserOut, UserRecord
from .errors import ConflictError
from .ids import new_user_id, utcnow

log = logging.getLogger(__name__)


class PasswordHasher:
    """bcrypt in a worker thread, so hashing never blocks the event loop."""

    def __init__(self, rounds: int = 12) -> None:
        self.rounds = rounds
        self._dummy: str | None = None

    def _hash(self, password: str) -> str:
        return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt(self.rounds)).decode()

    @staticmethod
    def _check(password: str, hashed: str) -> bool:
        try:
            return bcrypt.checkpw(password.encode("utf-8"), hashed.encode("utf-8"))
        except ValueError:  # malformed stored hash
            return False

    async def hash(self, password: str) -> str:
        return await asyncio.to_thread(self._hash, password)

    async def verify(self, password: str, hashed: str) -> bool:
        return await asyncio.to_thread(self._check, password, hashed)

    async def burn(self, password: str) -> None:
        """Spend the same time as a real check (unknown email): no user-enumeration timing."""
        if self._dummy is None:
            self._dummy = await self.hash("dummy-password-for-timing")
        await self.verify(password, self._dummy)


class UsersService:
    def __init__(self, users: UsersRepository, hasher: PasswordHasher | None = None) -> None:
        self.users = users
        self.hasher = hasher or PasswordHasher()

    async def register(self, email: str, password: str) -> UserOut:
        email = email.strip().lower()
        if await self.users.get_by_email(email) is not None:
            raise ConflictError("email already registered")
        record = UserRecord(
            id=new_user_id(),
            email=email,
            password_hash=await self.hasher.hash(password),
            created_at=utcnow(),
        )
        try:
            await self.users.add(record)
        except DuplicateKeyError as e:  # lost a race with a concurrent registration
            raise ConflictError("email already registered") from e
        log.info("registered user %s", record.id)
        return UserOut(user_id=record.id, email=record.email)

    async def verify(self, email: str, password: str) -> str | None:
        """Return the user id if the credentials are valid, else None."""
        user = await self.users.get_by_email(email.strip().lower())
        if user is None:
            await self.hasher.burn(password)
            return None
        if not await self.hasher.verify(password, user.password_hash):
            return None
        return user.id
