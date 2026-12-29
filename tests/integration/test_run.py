"""Story 2: several papers from search to summary, with saved responses and a fake screener."""

import re

import httpx
import pytest

from conftest import NOW
from grantworkflow.models import Criteria, ItemOutcome, Practice, RawScreening, Run, SourceDown
from grantworkflow.papers.pmc import PmcSource
from grantworkflow.pipeline import audit_paper, finish_run, start_audit, start_run


class FakeScreener:
    def __init__(self, fail_on=None):
        self.fail_on, self.seen = fail_on, []

    def screen(self, paper):
        self.seen.append(paper.pmcid)
        if paper.pmcid == self.fail_on:
            raise RuntimeError("bug")
        clean = {"result": "none identified", "explanation": "Checked.", "indicators": []}
        return RawScreening([{"practice": str(p), **clean} for p in Practice], "abc", "claude-test", NOW)


@pytest.fixture
def run(make_http, load_fixture, tmp_path):
    """Run a search in a pretend PMC. Papers in missing are not in the open dataset."""

    def go(pmc=(), pnas=(), limit=10, down=(), missing=(), screener=None, watch=None):
        def handler(request):
            url = request.url
            if "esearch" in url.path:
                name = "pnas" if "[journal]" in url.params["term"] else "pmc"
                if name in down:
                    return httpx.Response(503)
                ids = [str(n) for n in {"pmc": pmc, "pnas": pnas}[name]]
                answer = {"count": str(len(ids)), "idlist": ids[: int(url.params["retmax"])]}
                return httpx.Response(200, json={"esearchresult": answer})
            if url.path == "/":
                prefix = url.params["prefix"]
                found = "" if prefix in {f"PMC{n}." for n in missing} else (
                    f"<CommonPrefixes><Prefix>{prefix}1/</Prefix></CommonPrefixes>"
                )
                return httpx.Response(200, content=f"<ListBucketResult>{found}</ListBucketResult>")
            if url.path.endswith(".json"):
                return httpx.Response(200, json={})
            return httpx.Response(200, content=load_fixture("papers/no_references.xml"))

        http = make_http(handler)
        screener = screener or FakeScreener()
        output, state = tmp_path / "audits", tmp_path / "audits/.cache"
        criteria = Criteria("scent", ("pmc", "pnas"), limit)
        started = start_run(
            criteria, [PmcSource(http, "pmc"), PmcSource(http, "pnas")], state, now=lambda: NOW
        )

        def audit(item):
            if watch:
                watch(Run.from_json((state / f"run-{started.run_id}.json").read_text("utf-8")))
            return audit_paper(
                item.identifier,
                source=PmcSource(http),
                source_names=item.source_names,
                award_sources=[],
                screener=screener,
                output_dir=output,
                now=lambda: NOW,
            )

        summary = finish_run(started, audit, output, state, now=lambda: NOW)
        saved = Run.from_json((state / f"run-{started.run_id}.json").read_text("utf-8"))
        assert saved == started
        return started, summary.read_text("utf-8"), output, screener

    return go


def test_scenario_1_limit_and_outcomes(run):
    result, summary, output, _ = run(pmc=range(1, 31), pnas=range(101, 131), limit=10)
    assert len(result.items) == 10
    assert all(i.outcome is ItemOutcome.AUDITED for i in result.items)
    assert len(list(output.glob("*-PMC*.md"))) == 10
    assert all(f"| {i.identifier} |" in summary for i in result.items)
    # Both sources get a share of the limit.
    assert [i.source_names for i in result.items].count(("pnas",)) == 5


def test_limit_is_filled_when_one_source_has_few(run):
    result, *_ = run(pmc=range(1, 31), pnas=(101,), limit=6)
    assert len(result.items) == 6


def test_scenario_2_paper_found_twice_is_audited_once(run):
    result, summary, output, screener = run(pmc=(1, 2, 3), pnas=(3, 1))
    names = {i.identifier: i.source_names for i in result.items}
    assert names == {"PMC1": ("pmc", "pnas"), "PMC2": ("pmc",), "PMC3": ("pmc", "pnas")}
    assert sorted(screener.seen) == ["PMC1", "PMC2", "PMC3"]
    [file] = output.glob("*-PMC1.md")
    assert "**Found through**: pmc, pnas" in file.read_text("utf-8")
    assert "pmc, pnas" in next(x for x in summary.splitlines() if x.startswith("| PMC1 "))


def test_both_names_are_kept_when_the_limit_cuts_the_second_result(run):
    result, *_ = run(pmc=(1, 2), pnas=(9, 1), limit=2)
    assert {i.identifier: i.source_names for i in result.items} == {
        "PMC1": ("pmc", "pnas"),
        "PMC9": ("pnas",),
    }


def test_scenario_3_unavailable_paper_is_recorded(run):
    result, summary, _, screener = run(pmc=(1, 2), missing=(1,))
    assert [i.outcome for i in result.items] == [ItemOutcome.NOT_RETRIEVED, ItemOutcome.AUDITED]
    assert result.items[0].source_names == ("pmc",)
    assert "not in the PMC open-access dataset" in summary
    assert screener.seen == ["PMC2"]


def test_scenario_4_other_source_continues(run):
    result, summary, *_ = run(pnas=(1, 2), down=("pmc",))
    assert [i.outcome for i in result.items] == [ItemOutcome.AUDITED] * 2
    assert len(result.problems) == 1 and result.problems[0].startswith("pmc:")
    assert "503" in summary


def test_failing_paper_does_not_stop_the_rest(run):
    result, summary, *_ = run(pmc=(1, 2, 3), screener=FakeScreener(fail_on="PMC2"))
    done, failed = ItemOutcome.AUDITED, ItemOutcome.FAILED
    assert [i.outcome for i in result.items] == [done, failed, done]
    assert "bug" in summary


def test_every_source_down(run, tmp_path):
    with pytest.raises(SourceDown, match="pnas"):
        run(down=("pmc", "pnas"))
    assert not list(tmp_path.rglob("run-*"))


def test_nothing_found_still_gets_a_summary(run):
    result, summary, *_ = run()
    assert result.items == [] and "No papers matched" in summary


def test_state_is_saved_after_each_paper(run):
    seen = []
    run(pmc=(1, 2, 3), watch=lambda saved: seen.append(len(saved.pending())))
    assert seen == [3, 2, 1]


def test_runs_in_the_same_second_stay_apart(tmp_path):
    first = start_audit("PMC1", tmp_path, now=lambda: NOW)
    second = start_audit("PMC1", tmp_path, now=lambda: NOW)
    assert (first.run_id, second.run_id) == ("20261229T093000Z", "20261229T093000Z-2")
    assert len(list(tmp_path.glob("run-*.json"))) == 2


def test_reasons_are_escaped_once(make_http, tmp_path):
    from grantworkflow.models import RunItem

    single = start_audit("PMC1", tmp_path / "state", now=lambda: NOW)
    item = RunItem("PMC1", "T", ("pmc",), ItemOutcome.AUDITED_WITH_GAPS, "Award A_1: down", "a.md")
    path = finish_run(single, lambda _: item, tmp_path, tmp_path / "state", now=lambda: NOW)
    assert re.search(r"Award A\\_1: down", path.read_text("utf-8"))
