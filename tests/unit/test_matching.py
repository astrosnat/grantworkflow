from dataclasses import replace
from datetime import date

import pytest

from conftest import NOW
from grantworkflow.matching import resolve
from grantworkflow.models import (
    FUNDING_METADATA,
    Agency,
    Award,
    AwardStatus,
    CouldNotCheck,
    GrantReference,
    Mention,
    Paper,
)

PAPER = Paper(
    "PMC1",
    1,
    "T",
    "https://example.org",
    authors=("Ada B. Example", "Enrique M De La Cruz"),
    affiliations=("Department of Psychology, Example State University, Sampleton, EX 00001",),
    published="2023-03-14",
)
AWARD = Award(
    "R01GM900001",
    Agency.NIH,
    "NIH RePORTER",
    "https://example.org/1",
    NOW,
    recipient="EXAMPLE STATE UNIVERSITY",
    investigators=("EXAMPLE, ADA B.",),
    start=date(2021, 7, 1),
    end=date(2025, 6, 30),
)
REFERENCE = GrantReference(
    (Mention("R01 GM900001", FUNDING_METADATA),), "NIH", Agency.NIH, "R01GM900001"
)


class FakeSource:
    name = "Fake source"
    agencies = frozenset({Agency.NIH})

    def __init__(self, answer):
        self.answer = answer

    def lookup(self, agency, number):
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


def check(*awards, paper=PAPER, reference=REFERENCE):
    return resolve(reference, paper, [FakeSource(list(awards))])


def award(**changes):
    return replace(AWARD, **changes)


# --- Status table, in order ---


def test_unsupported_funder():
    reference = replace(REFERENCE, agency=None, normalized=None, funder_printed="Pew Trust")
    result = check(AWARD, reference=reference)
    assert result.status is AwardStatus.NOT_SUPPORTED
    assert "Pew Trust" in result.status_reason


def test_unknown_funder_is_ambiguous():
    reference = replace(REFERENCE, agency=None, normalized=None, funder_printed=None)
    assert check(AWARD, reference=reference).status is AwardStatus.AMBIGUOUS


def test_incomplete_number_is_ambiguous():
    assert check(AWARD, reference=replace(REFERENCE, normalized=None)).status is AwardStatus.AMBIGUOUS


def test_failed_lookup():
    result = resolve(REFERENCE, PAPER, [FakeSource(CouldNotCheck("portal is down"))])
    assert (result.status, result.status_reason) == (AwardStatus.COULD_NOT_CHECK, "portal is down")


def test_no_source_for_the_agency():
    assert resolve(REFERENCE, PAPER, []).status is AwardStatus.COULD_NOT_CHECK


def test_not_found():
    result = check()
    assert result.status is AwardStatus.NOT_FOUND
    assert result.awards == ()


def test_several_awards_are_all_listed():
    other = award(award_number="K99GM900001")
    result = check(AWARD, other)
    assert result.status is AwardStatus.AMBIGUOUS
    assert result.awards == (AWARD, other)


def test_verified():
    result = check(AWARD)
    assert (result.status, result.awards, result.status_reason) == (AwardStatus.VERIFIED, (AWARD,), None)


def test_unofficial_record_is_never_verified():
    assert check(award(official=False)).status is AwardStatus.AMBIGUOUS


# --- Fit checks ---


def test_agency_must_match():
    result = check(award(agency=Agency.NSF))
    assert result.status is AwardStatus.AMBIGUOUS
    assert "NSF" in result.status_reason


@pytest.mark.parametrize(
    ("published", "status"),
    [
        ("2021-06-30", AwardStatus.AMBIGUOUS),
        ("2021-07-01", AwardStatus.VERIFIED),
        ("2021-07", AwardStatus.VERIFIED),
        ("2021", AwardStatus.VERIFIED),
        ("2020", AwardStatus.AMBIGUOUS),
        ("2030-06-30", AwardStatus.VERIFIED),
        ("2030-07-01", AwardStatus.AMBIGUOUS),
        ("2030", AwardStatus.VERIFIED),
        ("2031", AwardStatus.AMBIGUOUS),
    ],
)
def test_publication_date(published, status):
    assert check(AWARD, paper=replace(PAPER, published=published)).status is status


def test_award_ending_on_leap_day():
    result = check(award(end=date(2024, 2, 29)), paper=replace(PAPER, published="2029-02-28"))
    assert result.status is AwardStatus.VERIFIED


@pytest.mark.parametrize("change", [{"start": None}, {"end": None}, {"start": None, "end": None}])
def test_missing_award_date_is_skipped_and_noted(change):
    result = check(award(**change))
    assert result.status is AwardStatus.VERIFIED
    assert "date" in result.status_reason


def test_missing_publication_date_is_noted():
    assert "date" in check(AWARD, paper=replace(PAPER, published=None)).status_reason


@pytest.mark.parametrize(
    "name",
    [
        "EXAMPLE, ADA B.",
        "Ada Example",
        "A. Example",
        "DE LA CRUZ, ENRIQUE M",
        "Enrique De La Cruz",
        "Énrique de la Cruz",
    ],
)
def test_investigator_alone_is_enough(name):
    result = check(award(investigators=(name,), recipient="SOMEWHERE ELSE"))
    assert result.status is AwardStatus.VERIFIED


@pytest.mark.parametrize("name", ["Zoe Example", "Ada Examples", "Cruz Beltran", ""])
def test_different_investigator_and_recipient(name):
    result = check(award(investigators=(name,), recipient="SOMEWHERE ELSE"))
    assert result.status is AwardStatus.AMBIGUOUS
    assert "SOMEWHERE ELSE" in result.status_reason


@pytest.mark.parametrize(
    ("recipient", "affiliation", "fits"),
    [
        ("YALE UNIV", "Department of Physics, Yale University, New Haven, CT", True),
        ("THE UNIVERSITY OF CHICAGO", "University of Chicago, Chicago, IL", True),
        ("WASHINGTON UNIVERSITY, THE", "Washington University in St. Louis, MO", True),
        ("WASHINGTON UNIVERSITY, THE", "University of Washington, Seattle, WA", False),
        ("UNIVERSITY OF CALIFORNIA BERKELEY", "University of California, Berkeley, CA", True),
        ("UNIVERSITY OF CALIFORNIA, SAN DIEGO", "University of California San Diego, La Jolla", True),
        ("THE REGENTS OF THE UNIVERSITY OF CALIFORNIA", "University of California, Davis", True),
        ("THE REGENTS OF THE UNIVERSITY OF CALIFORNIA", "University of Southern California", False),
        ("THE REGENTS OF THE UNIVERSITY OF CALIFORNIA", "California State University, Fresno", False),
        ("THE REGENTS OF THE UNIVERSITY OF CALIFORNIA", "Stanford University, California", False),
        ("UNIVERSITY OF WISCONSIN-MADISON", "University of Wisconsin–Madison, Madison, WI", True),
        ("RECTOR & VISITORS OF THE UNIVERSITY OF VIRGINIA", "University of Virginia", True),
        ("GEORGIA TECH RESEARCH CORP", "Georgia Institute of Technology, Atlanta", True),
        (
            "VIRGINIA POLYTECHNIC INSTITUTE & STATE UNIVERSITY",
            "Virginia Polytechnic Institute and State University, Blacksburg",
            True,
        ),
        ("THE LELAND STANFORD JUNIOR UNIVERSITY", "Stanford University, Stanford, CA", True),
        ("RUTGERS, THE STATE UNIVERSITY", "Rutgers University, Piscataway, NJ", True),
        ("UNIVERSITY", "Yale University", False),
        ("THE", "The University of Chicago", False),
    ],
)
def test_recipient_against_affiliation(recipient, affiliation, fits):
    result = check(
        award(investigators=(), recipient=recipient),
        paper=replace(PAPER, affiliations=(affiliation,)),
    )
    assert (result.status is AwardStatus.VERIFIED) == fits


def test_nothing_to_compare_is_ambiguous():
    assert check(award(investigators=(), recipient=None)).status is AwardStatus.AMBIGUOUS
    bare = replace(PAPER, authors=(), affiliations=())
    assert check(AWARD, paper=bare).status is AwardStatus.AMBIGUOUS
