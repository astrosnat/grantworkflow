import json
from datetime import date

import httpx
import pytest

from conftest import NOW
from grantworkflow.awards.nih import NihReporter
from grantworkflow.awards.nsf import NsfAwards
from grantworkflow.awards.usaspending import UsaSpending
from grantworkflow.models import Agency, CouldNotCheck


@pytest.fixture
def serve(make_http, load_fixture):
    """Answer every request with one fixture, or by calling a function."""

    def build(source, answer):
        def handler(request):
            reply = answer(request) if callable(answer) else answer
            if isinstance(reply, httpx.Response):
                return reply
            return httpx.Response(200, content=load_fixture(f"awards/{reply}.json"))

        return source(make_http(handler))

    return build


CASES = [
    (NihReporter, Agency.NIH, "R01GM900001"),
    (NsfAwards, Agency.NSF, "2190001"),
    (UsaSpending, Agency.DOD, "W911NF2119001"),
]


# --- Behaviour every source must share ---


@pytest.mark.parametrize(("source", "agency", "number"), CASES)
@pytest.mark.parametrize(
    "reply",
    [
        httpx.Response(503),
        httpx.Response(403),
        httpx.Response(200, content=b"<html>maintenance</html>"),
        httpx.Response(200, json={}),
        httpx.Response(200, json=[]),
        httpx.Response(200, json={"results": None, "response": {"serviceNotification": ["x"]}}),
        httpx.Response(200, json={"results": [{}], "meta": {"total": 1}, "response": {"award": [{}]}}),
    ],
)
def test_no_trustworthy_answer_is_never_an_empty_list(serve, source, agency, number, reply):
    with pytest.raises(CouldNotCheck) as error:
        serve(source, lambda request: reply).lookup(agency, number)
    assert error.value.reason


@pytest.mark.parametrize(
    ("source", "agency", "number", "fixture"),
    [(*CASES[0], "nih_none"), (*CASES[1], "nsf_none"), (*CASES[2], "usaspending_none")],
)
def test_valid_empty_answer(serve, source, agency, number, fixture):
    assert serve(source, fixture).lookup(agency, number) == []


# --- NIH ---


def test_nih_years_become_one_award(serve):
    [award] = serve(NihReporter, "nih_several_years").lookup(Agency.NIH, "R01GM900001")
    assert award.award_number == "R01GM900001"
    assert (award.start, award.end) == (date(2021, 7, 1), date(2025, 6, 30))
    assert award.record_url == "https://reporter.nih.gov/project-details/2023"
    assert award.recipient == "EXAMPLE STATE UNIVERSITY"
    assert award.investigators == ("Ada B. Example",)
    assert (award.record_source, award.retrieved_at) == ("NIH RePORTER", NOW)


def test_nih_ignores_other_projects_and_separates_distinct_ones(serve, load_fixture):
    data = json.loads(load_fixture("awards/nih_several_years.json"))
    data["results"][0]["core_project_num"] = "K99GM900001"
    data["results"][1]["core_project_num"] = "R01GM900009"
    source = serve(NihReporter, lambda request: httpx.Response(200, json=data))
    assert [a.award_number for a in source.lookup(Agency.NIH, "R01GM900001")] == ["R01GM900001"]
    assert {a.award_number for a in source.lookup(Agency.NIH, "GM900001")} == {
        "K99GM900001",
        "R01GM900001",
    }


def test_nih_uses_the_parent_record_of_a_centre_grant(serve, load_fixture):
    data = json.loads(load_fixture("awards/nih_several_years.json"))
    data["results"][1] |= {
        "subproject_id": "7001",
        "organization": {"org_name": "OTHER UNIVERSITY"},
        "principal_investigators": [{"full_name": "Cora Core"}],
    }
    source = serve(NihReporter, lambda request: httpx.Response(200, json=data))
    [award] = source.lookup(Agency.NIH, "R01GM900001")
    assert award.recipient == "EXAMPLE STATE UNIVERSITY"
    assert set(award.investigators) == {"Ada B. Example", "Cora Core"}


def test_nih_reads_every_page(serve, load_fixture):
    record = json.loads(load_fixture("awards/nih_several_years.json"))["results"][0]
    offsets = []

    def answer(request):
        body = json.loads(request.content)
        offsets.append(body["offset"])
        size = 500 if body["offset"] == 0 else 100
        return httpx.Response(200, json={"meta": {"total": 600}, "results": [record] * size})

    assert len(serve(NihReporter, answer).lookup(Agency.NIH, "R01GM900001")) == 1
    assert offsets == [0, 500]


# --- NSF ---


def test_nsf_award_without_email_addresses(serve):
    [award] = serve(NsfAwards, "nsf_one").lookup(Agency.NSF, "2190001")
    assert award.investigators == ("Ada Example", "Boris De La Sample")
    assert (award.start, award.end) == (date(2021, 6, 1), date(2025, 5, 31))
    assert award.record_url == "https://www.nsf.gov/awardsearch/showAward?AWD_ID=2190001"
    assert award.recipient == "Example State University"
    assert award.record_source == "NSF Awards"


def test_nsf_ignores_a_different_award(serve):
    assert serve(NsfAwards, "nsf_one").lookup(Agency.NSF, "2190002") == []


# --- USAspending ---


def by_award_type(**fixtures):
    def answer(request):
        codes = json.loads(request.content)["filters"]["award_type_codes"]
        return fixtures["grant" if "04" in codes else "contract"]

    return answer


def test_usaspending_grant(serve):
    source = serve(UsaSpending, by_award_type(grant="usaspending_grant", contract="usaspending_none"))
    [award] = source.lookup(Agency.DOD, "W911NF2119001")
    assert award.agency is Agency.DOD
    assert award.record_url == "https://www.usaspending.gov/award/ASST_NON_W911NF2119001_097"
    assert (award.start, award.end) == (date(2021, 1, 1), date(2024, 12, 31))
    assert (award.record_source, award.official) == ("USAspending", True)


def test_usaspending_contract_is_found_by_the_second_query(serve):
    source = serve(UsaSpending, by_award_type(grant="usaspending_none", contract="usaspending_contract"))
    [award] = source.lookup(Agency.DOE, "DEAC0206CH19001")
    assert award.recipient == "EXAMPLE LAB, LLC"


def test_usaspending_keeps_the_agency_named_by_the_record(serve):
    source = serve(UsaSpending, by_award_type(grant="usaspending_grant", contract="usaspending_none"))
    [award] = source.lookup(Agency.NASA, "W911NF2119001")
    assert award.agency is Agency.DOD


@pytest.mark.parametrize(
    ("agency", "number"),
    [
        (Agency.DOD, "W911NF0519001"),
        (Agency.DOD, "N000149919001"),
        (Agency.DOE, "DEFG0288ER13863"),
        (Agency.NASA, "NNX07AB12G"),
        (Agency.NASA, "NAG51234"),
        (Agency.USDA, "20066701390001"),
    ],
)
def test_usaspending_cannot_rule_out_awards_older_than_its_records(serve, agency, number):
    with pytest.raises(CouldNotCheck, match="2007"):
        serve(UsaSpending, "usaspending_none").lookup(agency, number)


@pytest.mark.parametrize(
    ("agency", "number"),
    [
        (Agency.DOD, "W911NF2119009"),
        (Agency.DOE, "DESC0090009"),
        (Agency.NASA, "80NSSC21K9009"),
        (Agency.NASA, "NNX15AB12G"),
        (Agency.USDA, "20216701390009"),
    ],
)
def test_usaspending_recent_award_can_be_not_found(serve, agency, number):
    assert serve(UsaSpending, "usaspending_none").lookup(agency, number) == []
