"""In-memory repositories implementing src/repositories/interfaces.py (no database needed)."""

from datetime import datetime
from typing import Any

from contracts import (
    DimensionScore,
    GateResult,
    Idea,
    IdeaVersion,
    RunStatus,
    StudentProfile,
    Verdict,
)

from src.repositories.errors import DuplicateKeyError, MissingReferenceError
from src.schemas import ApprovalOut, TraceIndexOut, TraceIndexUpdate, UserRecord


class FakeUsersRepo:
    def __init__(self) -> None:
        self.by_id: dict[str, UserRecord] = {}

    async def add(self, user: UserRecord) -> UserRecord:
        if any(u.email == user.email for u in self.by_id.values()):
            raise DuplicateKeyError("email")
        self.by_id[user.id] = user
        return user

    async def get_by_email(self, email: str) -> UserRecord | None:
        return next((u for u in self.by_id.values() if u.email == email), None)

    async def get_by_id(self, user_id: str) -> UserRecord | None:
        return self.by_id.get(user_id)


class FakeProfilesRepo:
    def __init__(self, users: FakeUsersRepo | None = None) -> None:
        self.users = users
        self.rows: dict[str, StudentProfile] = {}

    async def get(self, user_id: str) -> StudentProfile | None:
        return self.rows.get(user_id)

    async def save(self, profile: StudentProfile) -> StudentProfile:
        if self.users is not None and profile.user_id not in self.users.by_id:
            raise MissingReferenceError("user")
        self.rows[profile.user_id] = profile
        return profile


class FakeIdeasRepo:
    def __init__(self) -> None:
        self.ideas: dict[str, Idea] = {}
        self.versions: dict[tuple[str, int], IdeaVersion] = {}

    async def create(self, idea: Idea, first_version: IdeaVersion) -> None:
        if idea.id in self.ideas:
            raise DuplicateKeyError("idea")
        self.ideas[idea.id] = idea
        self.versions[(idea.id, first_version.version)] = first_version

    async def get(self, idea_id: str) -> Idea | None:
        return self.ideas.get(idea_id)

    async def list_for_user(self, user_id: str) -> list[Idea]:
        return [i for i in self.ideas.values() if i.user_id == user_id]

    async def add_version(self, version: IdeaVersion) -> IdeaVersion:
        key = (version.idea_id, version.version)
        if key in self.versions:
            raise DuplicateKeyError("version")
        if version.idea_id not in self.ideas:
            raise MissingReferenceError("idea")
        self.versions[key] = version
        return version

    async def list_versions(self, idea_id: str) -> list[IdeaVersion]:
        return sorted(
            (v for (i, _), v in self.versions.items() if i == idea_id), key=lambda v: v.version
        )

    async def get_version(self, idea_id: str, version: int) -> IdeaVersion | None:
        return self.versions.get((idea_id, version))

    async def latest_version(self, idea_id: str) -> IdeaVersion | None:
        versions = await self.list_versions(idea_id)
        return versions[-1] if versions else None


class FakeVerdictsRepo:
    def __init__(self) -> None:
        self.rows: list[tuple[str, Verdict, datetime]] = []

    async def save(self, verdict_id: str, verdict: Verdict, created_at: datetime) -> str:
        self.rows.append((verdict_id, verdict, created_at))
        return verdict_id

    async def latest_for_version(self, idea_id: str, version: int) -> Verdict | None:
        found = [v for _, v, _ in self.rows if v.idea_id == idea_id and v.version == version]
        return found[-1] if found else None

    async def latest_for_idea(self, idea_id: str) -> Verdict | None:
        found = [v for _, v, _ in self.rows if v.idea_id == idea_id]
        return found[-1] if found else None

    async def list_for_idea(self, idea_id: str) -> list[Verdict]:
        return [v for _, v, _ in self.rows if v.idea_id == idea_id]


class FakeRunsRepo:
    def __init__(self) -> None:
        self.rows: dict[str, RunStatus] = {}

    async def create(self, run: RunStatus, now: datetime) -> RunStatus:
        if run.run_id in self.rows:
            raise DuplicateKeyError("run")
        self.rows[run.run_id] = run
        return run

    async def get(self, run_id: str) -> RunStatus | None:
        return self.rows.get(run_id)

    async def update(self, run_id: str, changes: dict[str, Any], now: datetime) -> RunStatus | None:
        current = self.rows.get(run_id)
        if current is None:
            return None
        updated = current.model_copy(update=changes)
        self.rows[run_id] = updated
        return updated


class FakeApprovalsRepo:
    def __init__(self) -> None:
        self.rows: list[ApprovalOut] = []

    async def add(
        self,
        run_id: str,
        action: str,
        cost_estimate: float,
        decision: str,
        decided_at: datetime | None,
    ) -> ApprovalOut:
        out = ApprovalOut(
            id=len(self.rows) + 1,
            run_id=run_id,
            action=action,
            cost_estimate=cost_estimate,
            decision=decision,
            decided_at=decided_at,
        )
        self.rows.append(out)
        return out

    async def list_for_run(self, run_id: str) -> list[ApprovalOut]:
        return [a for a in self.rows if a.run_id == run_id]


class FakeTracesRepo:
    def __init__(self) -> None:
        self.rows: dict[str, TraceIndexOut] = {}

    async def upsert(self, run_id: str, update: TraceIndexUpdate, now: datetime) -> TraceIndexOut:
        out = TraceIndexOut(run_id=run_id, updated_at=now, **update.model_dump())
        self.rows[run_id] = out
        return out

    async def get(self, run_id: str) -> TraceIndexOut | None:
        return self.rows.get(run_id)

    async def list_recent(self, limit: int) -> list[TraceIndexOut]:
        return list(self.rows.values())[:limit]


class FakeConversationsRepo:
    def __init__(self) -> None:
        self.rows: dict[str, list[dict[str, Any]]] = {}

    async def get(self, idea_id: str) -> list[dict[str, Any]] | None:
        return self.rows.get(idea_id)

    async def save(self, idea_id: str, turns: list[dict[str, Any]]) -> list[dict[str, Any]]:
        self.rows[idea_id] = turns
        return turns


class Repos:
    """One fresh set of in-memory repositories."""

    def __init__(self) -> None:
        self.users = FakeUsersRepo()
        self.profiles = FakeProfilesRepo(self.users)
        self.ideas = FakeIdeasRepo()
        self.verdicts = FakeVerdictsRepo()
        self.runs = FakeRunsRepo()
        self.approvals = FakeApprovalsRepo()
        self.traces = FakeTracesRepo()
        self.conversations = FakeConversationsRepo()


def make_verdict(
    idea_id: str,
    version: int = 1,
    label: str = "GO",
    scores: dict[str, float] | None = None,
    run_id: str = "run_test",
) -> Verdict:
    dims = scores if scores is not None else {"demand_pain": 4.0, "competition": 3.0}
    return Verdict(
        idea_id=idea_id,
        version=version,
        run_id=run_id,
        verdict=label,  # type: ignore[arg-type]
        stability="STABLE",
        score=3.6,
        confidence=0.8,
        gates=GateResult(evidence="pass", feasibility="pass", risk="pass", duplicate="pass"),
        weights={d: 1 / 6 for d in dims},
        thresholds={"go": 3.5, "pivot": 2.5},
        scores=[
            DimensionScore(
                dimension=d,  # type: ignore[arg-type]
                score=s,
                confidence=0.7,
                evidence_ids=["card_00000001#c0"],
                rubric_version="r1",
                model="test",
            )
            for d, s in dims.items()
        ],
        n_sources=3,
        n_platforms=2,
    )
