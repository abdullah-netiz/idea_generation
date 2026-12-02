from typing import Literal

from pydantic import Field

from ._base import Strict

Goal = Literal["startup", "portfolio", "course_project"]
Compute = Literal["laptop", "free_gpu", "paid"]


class StudentProfile(Strict):
    user_id: str
    skills: list[str] = []
    hours_per_week: int = Field(ge=1, le=80)
    weeks_available: int = Field(ge=1, le=52)
    team_size: int = Field(default=1, ge=1, le=6)
    compute: Compute = "laptop"
    goal: Goal = "portfolio"
    interests: list[str] = []
    profile_version: int = 1

    @property
    def available_hours(self) -> int:
        return self.hours_per_week * self.weeks_available * self.team_size


class ProfileUpdate(Strict):
    """Body of PUT /profiles/{user_id}; profile_version is managed by M2."""

    skills: list[str] = []
    hours_per_week: int = Field(ge=1, le=80)
    weeks_available: int = Field(ge=1, le=52)
    team_size: int = Field(default=1, ge=1, le=6)
    compute: Compute = "laptop"
    goal: Goal = "portfolio"
    interests: list[str] = []
