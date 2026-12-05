from pydantic import BaseModel, ConfigDict


class Strict(BaseModel):
    """Base for every exchanged schema: unknown fields are rejected."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True)
