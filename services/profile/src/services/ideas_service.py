"""Ideas and their versions (every edit is a new version; version 1 is created with the idea)."""

from contracts import Idea, IdeaCreate, IdeaVersion, IdeaVersionCreate

from ..repositories.errors import DuplicateKeyError, MissingReferenceError
from ..repositories.interfaces import IdeasRepository, UsersRepository
from ..schemas import IdeaWithVersion
from .errors import ConflictError, InvalidInputError, NotFoundError
from .ids import new_idea_id, utcnow

MAX_VERSION_ATTEMPTS = 3


class IdeasService:
    def __init__(self, ideas: IdeasRepository, users: UsersRepository) -> None:
        self.ideas = ideas
        self.users = users

    async def create(self, body: IdeaCreate) -> IdeaWithVersion:
        if await self.users.get_by_id(body.user_id) is None:
            raise NotFoundError(f"user {body.user_id} not found")
        idea = Idea(id=new_idea_id(), user_id=body.user_id, title=body.title, source=body.source)
        first = IdeaVersion(
            idea_id=idea.id, version=1, text=body.text, created_at=utcnow(), parent_version=None
        )
        try:
            await self.ideas.create(idea, first)
        except MissingReferenceError as e:
            raise NotFoundError(f"user {body.user_id} not found") from e
        return IdeaWithVersion(idea=idea, version=first)

    async def _require(self, idea_id: str) -> Idea:
        idea = await self.ideas.get(idea_id)
        if idea is None:
            raise NotFoundError(f"idea {idea_id} not found")
        return idea

    async def get(self, idea_id: str) -> IdeaWithVersion:
        idea = await self._require(idea_id)
        latest = await self.ideas.latest_version(idea_id)
        if latest is None:  # cannot happen through this API (version 1 is created atomically)
            raise NotFoundError(f"idea {idea_id} has no versions")
        return IdeaWithVersion(idea=idea, version=latest)

    async def list_for_user(self, user_id: str) -> list[Idea]:
        return await self.ideas.list_for_user(user_id)

    async def list_versions(self, idea_id: str) -> list[IdeaVersion]:
        await self._require(idea_id)
        return await self.ideas.list_versions(idea_id)

    async def get_version(self, idea_id: str, version: int) -> IdeaVersion:
        found = await self.ideas.get_version(idea_id, version)
        if found is None:
            raise NotFoundError(f"idea {idea_id} has no version {version}")
        return found

    async def add_version(self, idea_id: str, body: IdeaVersionCreate) -> IdeaVersion:
        await self._require(idea_id)
        for _ in range(MAX_VERSION_ATTEMPTS):
            latest = await self.ideas.latest_version(idea_id)
            latest_no = latest.version if latest else 0
            parent = body.parent_version if body.parent_version is not None else latest_no or None
            if parent is not None and not 1 <= parent <= latest_no:
                raise InvalidInputError(
                    f"parent_version {parent} does not exist (latest is {latest_no})"
                )
            new = IdeaVersion(
                idea_id=idea_id,
                version=latest_no + 1,
                text=body.text,
                created_at=utcnow(),
                parent_version=parent,
            )
            try:
                return await self.ideas.add_version(new)
            except DuplicateKeyError:
                continue  # a concurrent edit took this number; recompute and retry
        raise ConflictError(f"could not add a version to {idea_id}; try again")
