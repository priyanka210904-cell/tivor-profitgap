"""Request bodies the API accepts. Unknown fields are refused (02 §19.2)."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field


class JobIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    client_id: str
    problem: str = Field(min_length=1, max_length=1000, description="2-3 lines: why is the company losing money?")


class Step7EscalationIn(BaseModel):
    """A person's decision on step 7's escalation card (04 §3.18): sort the card's names by hand, or try once more."""
    model_config = ConfigDict(extra="forbid")
    choice: str = Field(min_length=1, max_length=40)
    reason: str | None = Field(default=None, max_length=500,
                               description="Needed when you choose differently from our recommendation.")


class Step7AnswerIn(BaseModel):
    """A person's answer to one step-7 question: one of its options, or a category under "Something else"."""
    model_config = ConfigDict(extra="forbid")
    question_id: str = Field(min_length=1, max_length=40)
    option: str | None = Field(default=None, max_length=20)
    category: str | None = Field(default=None, max_length=60)
    reason: str | None = Field(default=None, max_length=500,
                               description="Needed when you choose differently from our recommendation.")
    # S7-2: an account's class (when "Choose its class from the list" is picked) and a typed trial-balance date
    account_class: str | None = Field(default=None, max_length=60)
    as_at: str | None = Field(default=None, max_length=10, description="YYYY-MM-DD")
