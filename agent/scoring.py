"""Check the LLM's answer and work out how much to trust it.

Three jobs, all in plain code so they can be tested and explained:
1. Drop any evidence whose quote isn't really in the signal it cites.
2. Calculate confidence from what was found. The LLM is never asked for a number.
3. Lower the fit call when the remaining evidence can't support it.
"""

import re

from agent.judge import number_signals
from agent.models import Evidence, JudgeOutput, Signal, Verdict

SOURCE_WEIGHT = {"careers": 0.35, "website": 0.30, "news": 0.25, "github": 0.10}
MIN_CONFIDENCE = 0.35
FALLBACK_QUESTION = "Which repetitive tasks take your team the most time each week?"


def normalise(text: str) -> str:
    text = text.casefold().replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')
    return re.sub(r"\s+", " ", text.replace("‹", "<")).strip(" .\"'…")


def check_evidence(evidence: list[Evidence], signals: list[Signal]) -> list[Evidence]:
    by_id = number_signals(signals)
    kept, seen = [], set()
    for item in evidence:
        signal = by_id.get(item.signal_id.strip("[] ").upper())
        quote = normalise(item.quote)
        if not signal or len(quote) < 12 or quote not in normalise(signal.text):
            continue
        if (signal.kind, quote, item.criterion) in seen:
            continue
        seen.add((signal.kind, quote, item.criterion))
        # Link to the exact article when the quote comes from a headline.
        url = next((k.url for k in signal.links if quote in normalise(k.text)), signal.url)
        kept.append(item.model_copy(update={"url": url, "signal_id": signal.kind}))
    return kept


def score(claimed: int, evidence: list[Evidence], signals: list[Signal]) -> dict[str, float]:
    """Each part is 0 to 1. `total` is a rule-based score, not a probability."""
    by_kind = {s.kind: s.source for s in signals}
    found = {s.source for s in signals if s.status == "ok"}
    cited = {by_kind[e.signal_id] for e in evidence}
    against = sum(e.direction == "against" for e in evidence)
    minority = min(against, len(evidence) - against) / len(evidence) if evidence else 0

    parts = {
        "sources_found": sum(SOURCE_WEIGHT[s] for s in found),
        "criteria_covered": min(len({e.criterion for e in evidence}), 3) / 3,
        "sources_cited": min(len(cited), 3) / 3,
        "quotes_verified": min(len(evidence) / claimed, 1) if claimed else 0,
        "agreement": 1 - 0.5 * minority,
    }
    total = (
        0.35 * parts["sources_found"]
        + 0.35 * parts["criteria_covered"]
        + 0.30 * parts["sources_cited"]
    )
    total *= parts["quotes_verified"] * parts["agreement"]
    limit = 0.45 if len(cited) < 2 else 0.90  # one source alone is never convincing
    parts["total"] = min(total, limit)
    return {name: round(value, 2) for name, value in parts.items()}


def finalise(output: JudgeOutput, signals: list[Signal], model: str) -> Verdict:
    evidence = check_evidence(output.evidence, signals)
    parts = score(len(output.evidence), evidence, signals)
    fit, notes = output.fit, []

    dropped = len(output.evidence) - len(evidence)
    if dropped:
        notes.append(f"Removed {dropped} evidence item(s) that were repeated or not in the source.")

    supports = [e for e in evidence if e.direction == "supports"]
    if fit == "strong":
        criteria = {e.criterion for e in supports}
        sources = {s.source for s in signals for e in supports if s.kind == e.signal_id}
        if "manual_work" not in criteria or len(criteria) < 2 or len(sources) < 2:
            fit = "possible"
            notes.append(
                "Lowered from strong: that needs manual-work evidence plus another criterion, "
                "from two different sources."
            )
    if fit == "possible" and not supports:
        fit = "not_enough_info"
        notes.append("Lowered from possible: no verified evidence supports it.")
    if fit == "poor" and len(supports) == len(evidence):
        fit = "not_enough_info"
        notes.append("Changed from poor: finding nothing is not proof of a poor fit.")
    if fit == "poor" and len(evidence) - len(supports) < 2:
        fit = "possible"
        notes.append("Changed from poor: one piece of evidence against is not enough for that.")
    if fit != "not_enough_info" and parts["total"] < MIN_CONFIDENCE:
        notes.append(f"Changed from {fit}: the evidence is too thin for a verdict.")
        fit = "not_enough_info"

    return Verdict(
        fit=fit, confidence=parts["total"], confidence_parts=parts, reasoning=output.reasoning,
        evidence=evidence, question=output.question, adjustments=notes, model=model,
    )  # fmt: skip


def verdict_without_signals(signals: list[Signal]) -> Verdict:
    """Nothing was found, so there is nothing for an LLM to reason about."""
    tried = "; ".join(f"{s.kind}: {s.error}" for s in signals)
    return Verdict(
        fit="not_enough_info", confidence=0, confidence_parts=score(0, [], signals),
        reasoning=f"No usable public information was found. {tried}",
        evidence=[], question=FALLBACK_QUESTION, model="none (no signals to judge)",
    )  # fmt: skip
