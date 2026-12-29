"""Story 3: a reviewer can see every gap and trace every claim using only the output."""

import re
from dataclasses import replace

import pytest

from conftest import NOW
from grantworkflow.models import (
    Agency,
    Award,
    CouldNotAssess,
    CouldNotCheck,
    Criteria,
    ItemOutcome,
    NotAvailable,
    Practice,
    RawScreening,
    SearchResult,
)
from grantworkflow.pipeline import audit_paper, finish_run, start_audit, start_run


class Source:
    name = "pmc"

    def __init__(self, papers):
        self.papers = papers

    def search(self, criteria):
        return SearchResult(tuple(self.papers), len(self.papers))

    def fetch(self, identifier):
        if self.papers[identifier] is None:
            raise NotAvailable("not in the open-access dataset")
        return replace(self.papers[identifier], pmcid=identifier)


class Awards:
    name = "NIH RePORTER"
    agencies = frozenset(Agency)

    def __init__(self, down=False):
        self.down = down

    def lookup(self, agency, number):
        if self.down:
            raise CouldNotCheck("portal_is down")
        if agency is not Agency.NIH:
            return []
        url = "https://reporter.nih.gov/project-details/1"
        return [Award("R01GM900001", agency, self.name, url, NOW, recipient="ELSEWHERE COLLEGE")]


class Screener:
    def __init__(self, quote="Giving rose (p = .048)."):
        self.quote = quote

    def screen(self, paper):
        if paper.pmcid == "PMC2":
            raise CouldNotAssess("no usable answer")
        clean = {"result": "none identified", "explanation": "Checked.", "indicators": []}
        found = [{"practice": str(p), **clean} for p in Practice]
        evidence = {"quote": self.quote, "reasoning": "Close to .05", "severity": "high"}
        found[0] |= {"result": "indicator found", "indicators": [evidence]}
        return RawScreening(found, "abc", "claude-test", NOW)


@pytest.fixture
def review(paper, tmp_path):
    def go(papers, down=False, single=False):
        source = Source({k: v and paper(v) for k, v in papers.items()})
        output, state = tmp_path / "audits", tmp_path / "state"
        if single:
            run = start_audit("PMC1", state, now=lambda: NOW)
        else:
            run = start_run(Criteria("scent", ("pmc",), 10, "2020"), [source], state, now=lambda: NOW)

        def audit(item):
            return audit_paper(
                item.identifier,
                source=source,
                source_names=item.source_names,
                award_sources=[Awards(down)],
                screener=Screener(),
                output_dir=output,
                run_id=run.run_id,
                now=lambda: NOW,
            )

        summary = finish_run(run, audit, output, state, now=lambda: NOW)
        return run, summary.read_text("utf-8"), output

    return go


def row(summary, pmcid):
    return next(line for line in summary.splitlines() if line.startswith(f"| {pmcid} "))


def test_scenario_1_portal_down_is_not_reported_as_not_found(review):
    run, summary, output = review({"PMC1": "all_agencies"}, down=True)
    text = (output / run.items[0].audit_file).read_text("utf-8")
    assert "could not be checked" in text and "not found" not in text


def test_every_gap_is_in_the_audit_file_and_the_summary(review):
    run, summary, output = review({"PMC1": "all_agencies", "PMC2": "all_agencies"}, down=True)
    for item in run.items:
        assert item.outcome is ItemOutcome.AUDITED_WITH_GAPS
        section = (output / item.audit_file).read_text("utf-8").split("## Checks Not Completed")[1]
        gaps = re.findall(r"^- ((?:Award|QRP screening).+)$", section, re.MULTILINE)
        assert len(gaps) >= 6
        assert all(gap in row(summary, item.identifier) for gap in gaps)
    assert "no usable answer" in row(summary, "PMC2")


def test_scenario_2_criteria_and_every_outcome(review):
    papers = {"PMC1": "all_agencies", "PMC2": "abstract_only", "PMC3": None}
    run, summary, output = review(papers)
    assert "scent" in summary and "2020" in summary
    for item in run.items:
        assert str(item.outcome) in row(summary, item.identifier)
    links = re.findall(r"\]\(([^)]+)\)", summary)
    assert len(links) == 2 and all((output / link).is_file() for link in links)


def test_summary_shows_what_needs_judgment(review):
    _, summary, _ = review({"PMC1": "all_agencies", "PMC3": "no_references"})
    assert "1 QRP indicator (1 high)" in row(summary, "PMC1")
    assert "1 ambiguous award" in row(summary, "PMC1")


def test_notices_are_in_the_summary(review):
    run, summary, _ = review({"PMC1": "correction"})
    assert "correction forward" in row(summary, "PMC1")


def test_scenario_3_auditing_again_keeps_the_first_file(review):
    first, _, output = review({"PMC1": "all_agencies"}, single=True)
    path = output / first.items[0].audit_file
    before = path.read_bytes()
    second, _, _ = review({"PMC1": "all_agencies"}, single=True)
    assert second.items[0].audit_file != first.items[0].audit_file
    assert path.read_bytes() == before


def test_every_claim_can_be_traced(review):
    run, _, output = review({"PMC1": "all_agencies"})
    text = (output / run.items[0].audit_file).read_text("utf-8")
    assert "<https://pmc.ncbi.nlm.nih.gov/articles/" in text
    assert "NIH RePORTER: <https://reporter.nih.gov/project-details/1>" in text
    assert "> Giving rose (p = .048)." in text and "**Location**: Results, paragraph 1" in text
    assert text.endswith(f"- **Result**: audited\n- **Run**: {run.run_id}\n")
