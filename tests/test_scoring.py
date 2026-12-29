from agent.models import Evidence, JudgeOutput, Link, Signal
from agent.scoring import check_evidence, finalise, verdict_without_signals

CAREERS = Signal(kind="careers", status="ok", url="https://acme.test/careers",
                 text="We are hiring 5 data entry clerks to process paper orders.")  # fmt: skip
NEWS = Signal(kind="news", status="ok", url="https://news.test",
              text="[2026-11-02] Acme opens two new warehouses (Daily)",
              links=[Link(text="[2026-11-02] Acme opens two new warehouses (Daily)",
                          url="https://news.test/article")])  # fmt: skip
SITE = Signal(kind="website", status="failed", error="HTTP 500")


def ev(signal_id, quote, criterion="manual_work", direction="supports"):
    return Evidence(criterion=criterion, direction=direction, claim="c", signal_id=signal_id,
                    quote=quote)  # fmt: skip


def answer(fit, *evidence):
    return JudgeOutput(fit=fit, reasoning="r", question="q?", evidence=list(evidence))


GOOD = (ev("S1", "hiring 5 data entry clerks"), ev("S2", "Acme opens two new warehouses", "growth"))


def test_strong_verdict_with_real_quotes_survives_and_links_to_the_article():
    v = finalise(answer("strong", *GOOD), [SITE, CAREERS, NEWS], "m")
    assert v.fit == "strong" and not v.adjustments
    assert [e.url for e in v.evidence] == ["https://acme.test/careers", "https://news.test/article"]
    assert 0.5 < v.confidence < 0.9


def test_invented_quotes_and_unknown_signals_are_dropped():
    fake = [ev("S1", "we use fax machines everywhere"), ev("S9", "hiring 5 data entry clerks")]
    assert check_evidence(fake, [CAREERS]) == []
    v = finalise(answer("strong", *fake), [CAREERS], "m")
    assert v.fit == "not_enough_info" and v.confidence < 0.35


def test_invented_quote_lowers_confidence():
    clean = finalise(answer("strong", *GOOD), [CAREERS, NEWS], "m")
    mixed = finalise(answer("strong", *GOOD, ev("S1", "totally invented quote")), [CAREERS, NEWS], "m")
    assert mixed.confidence < clean.confidence


def test_one_source_cannot_be_strong_or_confident():
    v = finalise(
        answer("strong", GOOD[0], ev("S1", "to process paper orders", "scale")), [CAREERS], "m"
    )
    assert v.fit == "possible" and v.confidence <= 0.45


def test_fewer_sources_means_less_confidence():
    both = finalise(answer("possible", *GOOD), [CAREERS, NEWS], "m")
    one = finalise(answer("possible", GOOD[0]), [CAREERS, SITE], "m")
    assert one.confidence < both.confidence


def test_absence_of_evidence_is_not_a_poor_fit():
    assert finalise(answer("poor"), [CAREERS, NEWS], "m").fit == "not_enough_info"


def test_poor_fit_needs_more_than_one_item_against():
    one = ev("S2", "Acme opens two new warehouses", "tech_gap", "against")
    two = ev("S1", "to process paper orders", "tech_gap", "against")
    signals = [CAREERS, NEWS]
    assert finalise(answer("poor", GOOD[0], one), signals, "m").fit == "possible"
    assert finalise(answer("poor", one, two), signals, "m").fit == "poor"


def test_mixed_evidence_lowers_confidence():
    against = ev("S2", "Acme opens two new warehouses", "growth", "against")
    mixed = finalise(answer("possible", GOOD[0], against), [CAREERS, NEWS], "m")
    assert mixed.confidence < finalise(answer("possible", *GOOD), [CAREERS, NEWS], "m").confidence


def test_no_signals():
    v = verdict_without_signals([SITE])
    assert v.fit == "not_enough_info" and v.confidence == 0 and "HTTP 500" in v.reasoning
