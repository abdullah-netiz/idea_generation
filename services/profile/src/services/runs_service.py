"""Run records: the orchestrator's resumable state machine lives in runs.state/status/context."""

from contracts import RunStatus

from ..repositories.errors import DuplicateKeyError
from ..repositories.interfaces import RunsRepository
from ..schemas import RunCreate, RunPatch
from .errors import ConflictError, NotFoundError
from .ids import new_run_id, utcnow


class RunsService:
    def __init__(self, runs: RunsRepository) -> None:
        self.runs = runs

    async def create(self, body: RunCreate) -> RunStatus:
        run = RunStatus(
            run_id=body.run_id or new_run_id(),
            user_id=body.user_id,
            kind=body.kind,
            state=body.state,
            status=body.status,
            result=body.result,
            context=body.context,
        )
        try:
            return await self.runs.create(run, utcnow())
        except DuplicateKeyError as e:
            raise ConflictError(f"run {run.run_id} already exists") from e

    async def get(self, run_id: str) -> RunStatus:
        run = await self.runs.get(run_id)
        if run is None:
            raise NotFoundError(f"run {run_id} not found")
        return run

    async def patch(self, run_id: str, body: RunPatch) -> RunStatus:
        # Only fields present in the body change; result/context may be cleared with null,
        # state/status are NOT NULL so an explicit null for them is ignored.
        changes = body.model_dump(exclude_unset=True)
        for key in ("state", "status"):
            if key in changes and changes[key] is None:
                del changes[key]
        if not changes:
            return await self.get(run_id)
        updated = await self.runs.update(run_id, changes, utcnow())
        if updated is None:
            raise NotFoundError(f"run {run_id} not found")
        return updated
