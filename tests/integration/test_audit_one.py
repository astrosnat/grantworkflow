"""Story 1 from identifier to audit file, with saved responses and a fake screener."""

import json

import httpx
import pytest

from conftest import NOW
from grantworkflow.awards.nih import NihReporter
from grantworkflow.awards.nsf import NsfAwards
from grantworkflow.awards.usaspending import UsaSpending
from grantworkflow.models import CouldNotAssess, ItemOutcome, Practice, RawScreening
from grantworkflow.papers.pmc import PmcSource
from grantworkflow.pipeline import audit_paper


class FakeScreener:
    def __init__(self, quote=None, error=None):
        self.quote, self.error, self.calls = quote, error, 0

    def screen(self, paper):
        self.calls += 1
        if self.error:
            raise self.error
        clean = {"result": "none identified", "explanation": "Checked.", "indicators": []}
        found = [{"practice": str(p), **clean} for p in Practice]
        if self.quote:
            evidence = {"quote": self.quote, "reasoning": "Close to .05", "severity": "high"}
            found[0] |= {"result": "indicator found", "indicators": [evidence]}
        return RawScreening(found, "abc123", "claude-test", NOW)


@pytest.fixture
def audit(make_http, load_fixture, tmp_path):
    def run(name="all_agencies", screener=None, down=(), identifier="PMC9000001"):
        def handler(request):
            host, path = request.url.host, request.url.path
            if any(part in host for part in down):
                return httpx.Response(503)
            if "amazonaws" in host:
                if path == "/":
                    return httpx.Response(
                        200,
                        content="<ListBucketResult><CommonPrefixes><Prefix>PMC9000001.1/</Prefix>"
                        "</CommonPrefixes></ListBucketResult>",
                    )
                if path.endswith(".json"):
                    return httpx.Response(200, json={"doi": "10.9999/synthetic.1"})
                return httpx.Response(200, content=load_fixture(f"papers/{name}.xml"))
            if "nih" in host:
                asked = json.loads(request.content)["criteria"]["project_nums"]
                fixture = "nih_several_years" if asked == ["R01GM900001"] else "nih_none"
            elif "nsf" in host:
                fixture = "nsf_one" if request.url.params["id"] == "2190001" else "nsf_none"
            else:
                query = json.loads(request.content)["filters"]
                wanted = query["award_ids"] == ["W911NF2119001"] and "04" in query["award_type_codes"]
                fixture = "usaspending_grant" if wanted else "usaspending_none"
            return httpx.Response(200, content=load_fixture(f"awards/{fixture}.json"))

        http = make_http(handler)
        item = audit_paper(
            identifier,
            source=PmcSource(http),
            award_sources=[NihReporter(http), NsfAwards(http), UsaSpending(http)],
            screener=screener or FakeScreener(),
            output_dir=tmp_path / "audits",
            now=lambda: NOW,
        )
        text = (tmp_path / "audits" / item.audit_file).read_text("utf-8") if item.audit_file else ""
        return item, text

    return run


def test_scenario_1_award_agency_and_official_record(audit):
    item, text = audit()
    assert item.outcome is ItemOutcome.AUDITED
    assert (item.title, item.source_names) == ("Scent and giving", ("pmc",))
    row = next(line for line in text.splitlines() if line.startswith("| R01 GM 900001"))
    assert "NIH" in row and "verified" in row and "https://reporter.nih.gov/project-details/2023" in row


def test_scenario_2_indicator_with_passage_and_location(audit):
    _, text = audit(screener=FakeScreener(quote="Giving rose (p = .048)."))
    assert "### p-hacking: high" in text
    assert "> Giving rose (p = .048)." in text
    assert "Results, paragraph 1" in text and "Close to .05" in text


def test_scenario_3_no_indicators_still_gets_a_file(audit):
    _, text = audit()
    assert "No indicators were identified" in text


def test_scenario_4_each_award_has_its_own_agency_and_status(audit):
    _, text = audit()
    table = text.split("## Awards")[1].split("###")[0]
    rows = [line.split(" | ") for line in table.splitlines() if line.startswith("| ")][2:]
    assert [(row[1], row[2]) for row in rows] == [
        ("NIH", "verified"),
        ("NSF", "verified"),
        ("DoD", "verified"),
        ("DoE", "not found"),
        ("NASA", "not found"),
        ("USDA", "not found"),
    ]


def test_award_source_down(audit):
    item, text = audit(down=("nih",))
    assert item.outcome is ItemOutcome.AUDITED_WITH_GAPS
    assert "could not be checked" in text and "verified" in text


def test_screener_failure(audit):
    item, text = audit(screener=FakeScreener(error=CouldNotAssess("Usage limit reached")))
    assert item.outcome is ItemOutcome.AUDITED_WITH_GAPS
    assert "Usage limit reached" in text and "R01 GM 900001" in text


def test_abstract_only_is_not_screened(audit):
    screener = FakeScreener()
    item, text = audit("abstract_only", screener)
    assert screener.calls == 0
    assert item.outcome is ItemOutcome.AUDITED_WITH_GAPS
    assert "Only an abstract" in text.split("## Checks Not Completed")[1]


def test_paper_source_down_writes_no_file(audit):
    item, _ = audit(down=("amazonaws",))
    assert item.outcome is ItemOutcome.NOT_RETRIEVED
    assert item.reason and item.audit_file is None


def test_unexpected_error_is_reported_not_raised(audit):
    item, _ = audit(screener=FakeScreener(error=RuntimeError("bug")))
    assert item.outcome is ItemOutcome.FAILED
    assert "bug" in item.reason


def test_no_references_and_retracted_or_corrected_papers(audit):
    assert "No reference found" in audit("no_references")[1]
    assert "correction forward" in audit("correction")[1]
