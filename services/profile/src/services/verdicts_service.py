"""Stored verdicts (written by the orchestrator after M11 decides) and idea comparison."""

from contracts import DIMENSIONS, Verdict

from ..repositories.errors import DuplicateKeyError
from ..repositories.interfaces import IdeasRepository, VerdictsRepository
from ..schemas import CompareOut, CompareSide
from .errors import ConflictError, NotFoundError
from .ids import new_verdict_id, utcnow


class VerdictsService:
    def __init__(self, verdicts: VerdictsRepository, ideas: IdeasRepository) -> None:
        self.verdicts = verdicts
        self.ideas = ideas

    async def save(self, verdict: Verdict) -> str:
        verdict_id = new_verdict_id()
        try:
            return await self.verdicts.save(verdict_id, verdict, utcnow())
        except DuplicateKeyError as e:
            raise ConflictError(f"verdict {verdict_id} already exists") from e

    async def by_version(self, idea_id: str, version: int) -> Verdict:
        verdict = await self.verdicts.latest_for_version(idea_id, version)
        if verdict is None:
            raise NotFoundError(f"no verdict for {idea_id} version {version}")
        return verdict

    async def for_idea(self, idea_id: str) -> list[Verdict]:
        return await self.verdicts.list_for_idea(idea_id)

    async def _side(self, idea_id: str) -> CompareSide:
        idea = await self.ideas.get(idea_id)
        if idea is None:
            raise NotFoundError(f"idea {idea_id} not found")
        verdict = await self.verdicts.latest_for_idea(idea_id)
        if verdict is not None:
            version = await self.ideas.get_version(idea_id, verdict.version)
        else:
            version = await self.ideas.latest_version(idea_id)
        scores: dict[str, float | None] = dict.fromkeys(DIMENSIONS)
        if verdict is not None:
            for s in verdict.scores:
                scores[s.dimension] = s.score
        return CompareSide(idea=idea, version=version, verdict=verdict, scores=scores)

    async def compare(self, a: str, b: str) -> CompareOut:
        return CompareOut(a=await self._side(a), b=await self._side(b), dimensions=list(DIMENSIONS))
