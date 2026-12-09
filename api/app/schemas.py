"""Request bodies. Everything the browser sends is validated here before it reaches a service."""
from typing import Any, Literal

from pydantic import BaseModel, Field


class LoginIn(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=256)


class ChangeIn(BaseModel):
    sheet: str
    key: dict[str, Any]
    column: str
    old: Any = None
    new: Any
    reason: str = Field(min_length=3, max_length=500)
    source: Literal["user_stated", "psi", "planner_decision"]


class ProposeIn(BaseModel):
    input_path: str
    reason: str = Field(min_length=3, max_length=500)
    changes: list[ChangeIn] = Field(min_length=1, max_length=200)


class RejectIn(BaseModel):
    why: str = Field(min_length=3, max_length=500)


class RunIn(BaseModel):
    input_path: str
    name: str | None = Field(default=None, max_length=80)
    mode: Literal["both", "constrained", "unconstrained"] = "both"
    preview: bool = False


class DecideIn(BaseModel):
    approve: bool
    reason: str | None = Field(default=None, max_length=500)
    acknowledge_non_yellow: bool = False        # required to approve a change set that touches cells outside the planner's yellow cells


class ApplyIn(BaseModel):
    acknowledge_non_yellow: bool = False


class CompareIn(BaseModel):
    before: str
    after: str
    label_before: str = Field(default="before", max_length=60)
    label_after: str = Field(default="after", max_length=60)


class SheetIn(BaseModel):
    run: str
    sheet: str
    filters: list[dict[str, Any]] | None = None
    columns: list[str] | None = None
    limit: int = Field(default=50, ge=1, le=500)
    row_from: int | None = Field(default=None, ge=1)
    row_to: int | None = Field(default=None, ge=1)


class AssistantCreateIn(BaseModel):
    input_path: str | None = None


class PageContextIn(BaseModel):
    path: str = Field(max_length=40)
    params: dict[str, str] = Field(default_factory=dict, max_length=8)


class AssistantMessageIn(BaseModel):
    text: str = Field(min_length=1, max_length=4000)
    page: PageContextIn | None = None                 # where the user is in the web app; validated again by moz_planner.ui_nav.clean_page
