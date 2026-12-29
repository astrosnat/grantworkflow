import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from grantworkflow.models import (
    FUNDING_METADATA,
    Agency,
    Award,
    AwardStatus,
    Criteria,
    GrantReference,
    ItemOutcome,
    Location,
    Mention,
    Practice,
    PracticeOutcome,
    PracticeResult,
    Run,
    RunItem,
    Screening,
    Severity,
)

NOW = datetime(2026, 12, 29, 9, 30, tzinfo=UTC)
SCHEMA = (
    Path(__file__).parents[2]
    / "specs/001-paper-qrp-audit/contracts/screening-output.schema.json"
)


def award(official=True):
    return Award("R01GM000001", Agency.NIH, "NIH RePORTER", "https://example.org/1", NOW, official)


def reference():
    return GrantReference((Mention("R01 GM000001", FUNDING_METADATA),), agency=Agency.NIH)


def all_practices(outcome=PracticeOutcome.NONE_IDENTIFIED):
    return tuple(PracticeResult(p, outcome, "checked") for p in Practice)


def test_vocabulary_matches_the_screening_contract():
    item = json.loads(SCHEMA.read_text(encoding="utf-8"))["properties"]["results"]["items"]
    indicator = item["properties"]["indicators"]["items"]
    assert item["properties"]["practice"]["enum"] == list(Practice)
    assert item["properties"]["result"]["enum"] == list(PracticeOutcome)
    assert indicator["properties"]["severity"]["enum"] == list(Severity)


def test_location_text():
    assert str(Location("Methods", 3)) == "Methods, paragraph 3"
    assert str(FUNDING_METADATA) == "funding metadata"


def test_verified_needs_exactly_one_official_award():
    checked = reference().with_result(AwardStatus.VERIFIED, awards=(award(),))
    assert checked.status == "verified"
    assert checked.printed == "R01 GM000001"
    for awards in [(), (award(), award()), (award(official=False),)]:
        with pytest.raises(ValueError):
            reference().with_result(AwardStatus.VERIFIED, awards=awards)


@pytest.mark.parametrize("status", [s for s in AwardStatus if s is not AwardStatus.VERIFIED])
def test_every_other_status_needs_a_reason(status):
    with pytest.raises(ValueError):
        reference().with_result(status)
    assert reference().with_result(status, "because").status_reason == "because"


def test_indicator_found_requires_an_indicator():
    with pytest.raises(ValueError):
        PracticeResult(Practice.HARKING, PracticeOutcome.INDICATOR_FOUND, "x")


def test_complete_screening_needs_each_practice_once():
    details = {"skill_hash": "abc", "model": "m", "screened_at": NOW}
    assert Screening(all_practices(), **details).complete
    with pytest.raises(ValueError):
        Screening(all_practices()[:-1], **details)
    with pytest.raises(ValueError):
        Screening(all_practices() + all_practices()[:1], **details)
    with pytest.raises(ValueError):
        Screening(all_practices())
    assert not Screening(not_assessed_reason="only an abstract is available").complete


def test_run_survives_json():
    run = Run(
        "20261229T093000Z",
        Criteria("mémoire", ("pmc", "pnas"), 10, date_from="2020"),
        NOW,
        [
            RunItem("PMC1", "Title", ("pmc",), ItemOutcome.AUDITED, None, "a.md"),
            RunItem("PMC2"),
        ],
    )
    loaded = Run.from_json(run.to_json())
    assert loaded == run
    assert [item.identifier for item in loaded.pending()] == ["PMC2"]
    assert loaded.items[0].outcome is ItemOutcome.AUDITED

    run.finished_at = NOW
    assert Run.from_json(run.to_json()) == run
