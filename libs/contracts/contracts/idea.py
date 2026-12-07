from datetime import datetime
from typing import Literal

from pydantic import Field

from ._base import Strict


class Idea(Strict):
    id: str
    user_id: str
    title: str
    source: Literal["own", "generated"]


class IdeaCreate(Strict):
    user_id: str
    title: str = Field(min_length=3, max_length=200)
    text: str = Field(min_length=20, max_length=2000)
    source: Literal["own", "generated"] = "own"


class IdeaVersion(Strict):
    idea_id: str
    version: int
    text: str
    created_at: datetime
    parent_version: int | None = None


class IdeaVersionCreate(Strict):
    text: str = Field(min_length=20, max_length=2000)
    parent_version: int | None = None
