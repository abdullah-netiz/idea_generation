"""Per-run budgets: tokens, pages, steps and cost (Guide §7, config/budgets.yaml).

    budget = Budget(redis, run_id)
    await budget.check(cost=0.01)       # raises NeedsApproval / BudgetExceeded before spending
    await budget.charge(cost=0.01, tokens=900)

Over `max_cost_usd` -> NeedsApproval (the orchestrator asks the user, U4).
Approved runs may go up to `hard_cost_usd`, never beyond -> BudgetExceeded.
"""

from dataclasses import dataclass
from typing import Any

from .cache import TTL_EVENTS_S, budget_key
from .config import load_config
from .metrics import BUDGET_EXCEEDED


class BudgetError(Exception):
    def __init__(self, resource: str, used: float, requested: float, limit: float) -> None:
        super().__init__(f"{resource}: used {used} + requested {requested} > limit {limit}")
        self.resource = resource
        self.used = used
        self.requested = requested
        self.limit = limit


class NeedsApproval(BudgetError):
    """The step would cross the soft cost limit; ask the user first."""


class BudgetExceeded(BudgetError):
    """A hard limit would be crossed; the step must not run."""


@dataclass
class Usage:
    steps: int = 0
    tokens: int = 0
    pages: int = 0
    cost: float = 0.0
    approved: bool = False

    def as_dict(self) -> dict[str, Any]:
        return {
            "steps": self.steps,
            "tokens": self.tokens,
            "pages": self.pages,
            "cost": round(self.cost, 6),
            "approved": self.approved,
        }


def default_limits() -> dict[str, float]:
    return dict(load_config("budgets")["per_run"])


class Budget:
    def __init__(self, redis, run_id: str, limits: dict[str, float] | None = None) -> None:  # type: ignore[no-untyped-def]
        self.redis = redis
        self.run_id = run_id
        self.key = budget_key(run_id)
        self.limits = limits or default_limits()

    async def usage(self) -> Usage:
        raw = await self.redis.hgetall(self.key)
        return Usage(
            steps=int(float(raw.get("steps", 0))),
            tokens=int(float(raw.get("tokens", 0))),
            pages=int(float(raw.get("pages", 0))),
            cost=float(raw.get("cost", 0.0)),
            approved=raw.get("approved") == "1",
        )

    async def check(
        self, *, tokens: int = 0, pages: int = 0, steps: int = 0, cost: float = 0.0
    ) -> Usage:
        u = await self.usage()
        hard_checks = [
            ("steps", u.steps, steps, self.limits["max_steps"]),
            ("tokens", u.tokens, tokens, self.limits["max_tokens"]),
            ("pages", u.pages, pages, self.limits["max_pages_fetched"]),
            ("cost", u.cost, cost, self.limits["hard_cost_usd"]),
        ]
        for name, used, req, limit in hard_checks:
            if req and used + req > limit:
                BUDGET_EXCEEDED.labels(name).inc()
                raise BudgetExceeded(name, used, req, limit)
        soft = self.limits["max_cost_usd"]
        if cost and not u.approved and u.cost + cost > soft:
            BUDGET_EXCEEDED.labels("cost_soft").inc()
            raise NeedsApproval("cost", u.cost, cost, soft)
        return u

    async def charge(
        self, *, tokens: int = 0, pages: int = 0, steps: int = 0, cost: float = 0.0
    ) -> Usage:
        await self.check(tokens=tokens, pages=pages, steps=steps, cost=cost)
        return await self.record(tokens=tokens, pages=pages, steps=steps, cost=cost)

    async def record(
        self, *, tokens: int = 0, pages: int = 0, steps: int = 0, cost: float = 0.0
    ) -> Usage:
        pipe = self.redis.pipeline()
        if tokens:
            pipe.hincrby(self.key, "tokens", tokens)
        if pages:
            pipe.hincrby(self.key, "pages", pages)
        if steps:
            pipe.hincrby(self.key, "steps", steps)
        if cost:
            pipe.hincrbyfloat(self.key, "cost", cost)
        pipe.expire(self.key, TTL_EVENTS_S)
        await pipe.execute()
        return await self.usage()

    async def approve(self) -> None:
        await self.redis.hset(self.key, "approved", "1")
        await self.redis.expire(self.key, TTL_EVENTS_S)
