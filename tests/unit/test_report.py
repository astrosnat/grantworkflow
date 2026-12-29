import re
from dataclasses import replace
from datetime import date

import pytest

from conftest import NOW
from grantworkflow.models import (
    FUNDING_METADATA,
    Agency,
    Award,
    AwardStatus,
    GrantReference,
    Location,
    Mention,
    Practice,
    PracticeOutcome,
    PracticeResult,
    QRPIndicator,
    Screening,
    Severity,
)
from grantworkflow.report import find_gaps, render_audit, write_audit

AWARD = Award(
    "R01GM900001",
    Agency.NIH,
    "NIH RePORTER",
    "https://reporter.nih.gov/project-details/1",
    NOW,
    title="Scent | giving",
    recipient="EXAMPLE STATE UNIVERSITY",
    start=date(2021, 7, 1),
    end=date(2025, 6, 30),
)
REFERENCE = GrantReference(
    (Mention("R01 GM900001", FUNDING_METADATA),), "NIH", Agency.NIH, "R01GM900001"
)
VERIFIED = REFERENCE.with_result(AwardStatus.VERIFIED, awards=(AWARD,))
UNCHECKED = REFERENCE.with_result(AwardStatus.COULD_NOT_CHECK, "portal is down")


def screening(*changed, **options):
    replaced = {r.practice: r for r in changed}
    clean = PracticeOutcome.NONE_IDENTIFIED
    found = tuple(replaced.get(p, PracticeResult(p, clean, "Checked.")) for p in Practice)
    return Screening(found, "abc123", "claude-test", NOW, **options)


FLAG = PracticeResult(
    Practice.P_HACKING,
    PracticeOutcome.INDICATOR_FOUND,
    "Close to the threshold.",
    (
        QRPIndicator(
            Practice.P_HACKING,
            "Giving rose (p = .048).",
            Location("Results", 1),
            "Just below .05",
            Severity.HIGH,
        ),
    ),
)


def headings(text, level=2):
    return re.findall(rf"^{'#' * level} (.+)$", text, re.MULTILINE)


def test_sections_are_always_present_and_in_order(paper):
    expected = ["Paper", "Awards", "QRP Evidence", "Checks Not Completed", "Method"]
    for references, result in [
        ((), Screening(not_assessed_reason="only an abstract is available")),
        ((VERIFIED, UNCHECKED), screening(FLAG)),
    ]:
        text = render_audit(paper("all_agencies"), references, result, NOW)
        assert headings(text) == expected
        assert "for human review" in text and "not findings of misconduct" in text


def test_paper_details(paper):
    text = render_audit(replace(paper("correction"), retracted=True), (), screening(), NOW)
    for expected in [
        "Scent and giving",
        "Ada B. Example",
        "PMC9000001",
        "10.9999/synthetic.6",
        "2023-03-14",
        "correction forward",
        "RETRACTED",
        "2026-12-29",
    ]:
        assert expected in text


def test_award_details_and_source(paper):
    text = render_audit(paper("all_agencies"), (VERIFIED,), screening(), NOW)
    for expected in [
        "R01 GM900001",
        "NIH RePORTER",
        "https://reporter.nih.gov/project-details/1",
        "verified",
        "EXAMPLE STATE UNIVERSITY",
        "2021-07-01",
        "funding metadata",
    ]:
        assert expected in text


def test_every_ambiguous_match_is_listed_with_the_reason(paper):
    other = replace(AWARD, award_number="K99GM900001", record_url="https://example.org/2")
    reference = REFERENCE.with_result(AwardStatus.AMBIGUOUS, "2 awards match", (AWARD, other))
    text = render_audit(paper("all_agencies"), (reference,), screening(), NOW)
    assert "K99GM900001" in text and "https://example.org/2" in text and "2 awards match" in text


def test_not_found_names_where_it_looked(paper):
    reference = REFERENCE.with_result(AwardStatus.NOT_FOUND, "NIH RePORTER has no such award")
    assert "NIH RePORTER" in render_audit(paper("all_agencies"), (reference,), screening(), NOW)


def test_no_references(paper):
    text = render_audit(paper("no_references"), (), screening(), NOW)
    assert "No reference found" in text


def test_no_indicators_still_lists_every_practice(paper):
    text = render_audit(paper("all_agencies"), (), screening(), NOW)
    evidence = text.split("## QRP Evidence")[1].split("## Checks")[0]
    for practice in Practice:
        assert f"| {practice} | none identified |" in evidence
    assert "No indicators were identified" in evidence


def test_indicator(paper):
    text = render_audit(paper("all_agencies"), (), screening(FLAG, discarded_quotes=2), NOW)
    assert "### p-hacking: high" in text
    assert "> Giving rose (p = .048)." in text
    assert "Results, paragraph 1" in text and "Just below .05" in text
    assert re.search(r"discarded.*2", text, re.IGNORECASE)


def test_gaps(paper):
    partial = PracticeResult(
        Practice.OUTCOME_SWITCHING, PracticeOutcome.COULD_NOT_ASSESS, "No protocol is cited."
    )
    assert find_gaps((VERIFIED,), screening()) == []
    assert "portal is down" in find_gaps((UNCHECKED,), screening())[0]
    unscreened = Screening(not_assessed_reason="only an abstract is available")
    assert "only an abstract" in find_gaps((), unscreened)[0]

    text = render_audit(paper("all_agencies"), (UNCHECKED,), screening(partial), NOW)
    section = text.split("## Checks Not Completed")[1].split("## Method")[0]
    assert "portal is down" in section and "No protocol is cited" in section
    clean = render_audit(paper("all_agencies"), (VERIFIED,), screening(), NOW)
    assert "None" in clean.split("## Checks Not Completed")[1].split("## Method")[0]


def test_outside_text_cannot_change_the_structure(paper):
    hostile = "x\n## Fake\n| a | <script>alert(1)</script> [link](http://evil.example)"
    quote = QRPIndicator(
        Practice.P_HACKING, "# not a heading", Location("Results | x", 1), hostile, Severity.LOW
    )
    result = replace(FLAG, explanation=hostile, indicators=(quote,))
    reference = replace(
        REFERENCE.with_result(AwardStatus.AMBIGUOUS, hostile, (replace(AWARD, title=hostile),)),
        mentions=(Mention(hostile, FUNDING_METADATA),),
    )
    page = replace(paper("injection"), authors=(hostile,), notices=(hostile,))
    text = render_audit(page, (reference,), screening(result), NOW)
    plain = render_audit(paper("all_agencies"), (VERIFIED,), screening(FLAG), NOW)
    assert headings(text) == headings(plain)
    assert len(headings(text, 1)) == 1
    assert "<script>" not in text.replace("\\<", "")
    assert "](http" not in text.replace("\\]", "")
    for row in [line for line in text.splitlines() if line.startswith("|")]:
        cells = len(re.findall(r"(?<!\\)\|", row))
        assert cells in (3, 6), row


def test_existing_file_is_never_changed(paper, tmp_path):
    folder = tmp_path / "audits"
    first = write_audit(folder, paper("all_agencies"), (), screening(), NOW)
    assert first.name == "20261229T093000Z-PMC9000001.md"
    first.write_text("reviewed by hand", encoding="utf-8")
    second = write_audit(folder, paper("all_agencies"), (), screening(), NOW)
    assert second != first and second.exists()
    assert first.read_text(encoding="utf-8") == "reviewed by hand"


def test_file_is_utf8(paper, tmp_path):
    page = replace(paper("all_agencies"), title="Übergrößen – β")
    path = write_audit(tmp_path, page, (), screening(), NOW)
    assert "Übergrößen – β" in path.read_bytes().decode("utf-8")


@pytest.mark.parametrize("title", [None, ""])
def test_missing_title(paper, title):
    assert "not stated" in render_audit(replace(paper("all_agencies"), title=title), (), screening(), NOW)


def test_long_award_description_is_shortened(paper):
    award = replace(AWARD, title="BUGS &#39;INHERIT&#39; BACTERIA " + "WORD " * 200)
    reference = REFERENCE.with_result(AwardStatus.VERIFIED, awards=(award,))
    text = render_audit(paper("all_agencies"), (reference,), screening(), NOW)
    [line] = [x for x in text.splitlines() if x.startswith("- **Award title**")]
    assert "BUGS 'INHERIT' BACTERIA" in line and "shortened" in line and len(line) < 350
