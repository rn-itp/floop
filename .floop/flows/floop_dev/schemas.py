# ABOUTME: Structured outputs of the floop-dev agents: the planner, the plan reviewer, and the
# ABOUTME: implementer and reviewer each round (validated by the factory against these models).
from typing import Literal

from pydantic import BaseModel, Field


class PlannerOutput(BaseModel):
    title: str = Field(description="Short title of the change, e.g. the issue title")
    summary: str = Field(
        description=(
            "What changes and why, in two to four sentences; it is the plan's part of the PR data"
        )
    )
    plan_mdx: str = Field(description="The whole plan as MDX, shown at the plan gate")
    assumptions: list[str] = Field(default_factory=list)


class PlanFinding(BaseModel):
    severity: Literal["blocking", "non-blocking"]
    text: str


class PlanReviewOutput(BaseModel):
    verdict: Literal["approve", "revise"]
    findings: list[PlanFinding] = Field(
        default_factory=list, description="Problems in the plan; empty when there are none"
    )


class FindingResponse(BaseModel):
    finding_id: str = Field(description="Id of an open finding, e.g. F1")
    status: Literal["fixed", "rejected"]
    argument: str = Field("", description="Why the finding is rejected (empty when fixed)")


class ImplementerOutput(BaseModel):
    summary: str = Field(description="What you changed this round, in a few sentences")
    assumptions: list[str] = Field(default_factory=list)
    responses: list[FindingResponse] = Field(
        default_factory=list, description="One entry per open finding you were given"
    )
    blocked: str | None = Field(
        None, description="A question for the human if you cannot continue; otherwise null"
    )


class NewFinding(BaseModel):
    severity: Literal["blocking", "non-blocking"]
    text: str


class LedgerUpdate(BaseModel):
    finding_id: str
    action: Literal["accept", "dispute", "reopen"] = Field(
        description="accept or dispute a rejected finding; reopen a fixed one that is not fixed"
    )
    reason: str = ""


class ReviewerOutput(BaseModel):
    verdict: Literal["approve", "revise"]
    findings: list[NewFinding] = Field(
        default_factory=list, description="New problems only; never repeat a ledger finding"
    )
    ledger_updates: list[LedgerUpdate] = Field(default_factory=list)
    assumptions: list[str] = Field(default_factory=list)


class PrDescription(BaseModel):
    description: str = Field(description="The PR description in Markdown, without `Closes`")
