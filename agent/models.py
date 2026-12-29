"""The shapes of data that move through the pipeline."""

from typing import Literal

from pydantic import BaseModel, Field

Fit = Literal["strong", "possible", "poor", "not_enough_info"]
Criterion = Literal["manual_work", "growth", "scale", "tech_gap", "readiness"]

# Which independent source each kind of signal belongs to.
SOURCE_OF = {
    "website": "website",
    "careers": "careers",
    "openings": "careers",
    "news": "news",
    "github": "github",
}


class Link(BaseModel):
    text: str
    url: str


class Signal(BaseModel):
    kind: Literal["website", "careers", "openings", "news", "github"]
    status: Literal["ok", "empty", "failed"]  # empty = looked, found nothing useful
    url: str = ""
    text: str = ""
    error: str = ""
    temporary: bool = False  # failed in a way that may work later (busy, slow)
    links: list[Link] = Field(default_factory=list)  # e.g. one per news headline

    @property
    def source(self) -> str:
        return SOURCE_OF[self.kind]


class Evidence(BaseModel):
    """One claim. `quote` must appear word for word in the signal it cites."""

    criterion: Criterion
    direction: Literal["supports", "against"]
    claim: str
    signal_id: str
    quote: str
    url: str = ""  # filled in by our code, never by the LLM


class JudgeOutput(BaseModel):
    """Exactly what we ask the LLM to return."""

    fit: Fit
    reasoning: str = Field(min_length=1)
    evidence: list[Evidence]
    question: str = Field(min_length=1)


class Verdict(BaseModel):
    """The final result, after our code has checked the LLM's answer."""

    fit: Fit
    confidence: float
    confidence_parts: dict[str, float]
    reasoning: str
    evidence: list[Evidence]
    question: str
    adjustments: list[str] = Field(default_factory=list)
    model: str
