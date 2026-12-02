"""Request / response bodies of M5 POST /fetch (02_SHARED_CONTRACTS, A-05)."""

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

FetchKind = Literal["json", "html", "text", "llm"]


class FetchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    url: str = Field(min_length=8, max_length=4096)
    kind: FetchKind = "json"
    run_id: str | None = None
    agent: str | None = None
    params: dict[str, str | int | float | bool] = {}
    headers: dict[str, str] = {}
    llm_payload: dict[str, Any] | None = None

    @model_validator(mode="after")
    def _llm_payload_rule(self) -> "FetchRequest":
        if self.kind == "llm" and self.llm_payload is None:
            raise ValueError("kind=llm requires llm_payload")
        if self.kind != "llm" and self.llm_payload is not None:
            raise ValueError("llm_payload is only allowed with kind=llm")
        return self


class FetchResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: int
    url: str
    content_type: str = ""
    body: str = ""
    from_cache: bool = False
    sanitised: bool = False
    removed_spans: int = 0
    bytes: int = 0
