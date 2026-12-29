"""Interrupted runs: finished work is kept and only pending papers are processed."""

from dataclasses import replace
from datetime import timedelta

import pytest

from conftest import NOW
from grantworkflow import pipeline
from grantworkflow.models import (
    Criteria,
    ItemOutcome,
    Practice,
    RawScreening,
    Run,
    ScreenerUnavailable,
    SearchResult,
)
from grantworkflow.pipeline import UnknownRun, audit_paper, finish_run, resume_run, start_run

RUN_ID = "20261229T093000Z"


class Source:
    name = "pmc"

    def __init__(self, paper):
        self.paper = paper

    def search(self, criteria):
        return SearchResult(("PMC1", "PMC2", "PMC3"), 3)

    def fetch(self, identifier):
        return replace(self.paper, pmcid=identifier, title="A | title_1")


class Screener:
    def __init__(self, stop_on=None, error=KeyboardInterrupt):
        self.stop_on, self.error, self.seen = stop_on, error, []

    def screen(self, paper):
        if paper.pmcid == self.stop_on:
            raise self.error
        self.seen.append(paper.pmcid)
        clean = {"result": "none identified", "explanation": "Checked.", "indicators": []}
        return RawScreening([{"practice": str(p), **clean} for p in Practice], "abc", "claude-test", NOW)


@pytest.fixture
def work(paper, tmp_path):
    """Start or resume a run in tmp_path."""

    class Work:
        output, state = tmp_path / "audits", tmp_path / "audits/.cache"
        source = Source(paper("no_references"))

        def start(self, **options):
            criteria = Criteria("scent", ("pmc",), 10)
            return start_run(criteria, [self.source], self.state, now=lambda: NOW, **options)

        def finish(self, run, screener):
            def audit(item):
                return audit_paper(
                    item.identifier,
                    source=self.source,
                    source_names=item.source_names,
                    award_sources=[],
                    screener=screener,
                    output_dir=self.output,
                    run_id=run.run_id,
                    now=lambda: NOW + timedelta(minutes=1),
                )

            return finish_run(run, audit, self.output, self.state, now=lambda: NOW)

        def resume(self, run_id=RUN_ID):
            return resume_run(run_id, self.output, self.state)

        def audits(self):
            return {p.name: p.read_bytes() for p in self.output.glob("*-PMC*.md")}

        def summary(self):
            return (self.output / f"run-{RUN_ID}.md").read_text("utf-8")

    return Work()


def test_only_pending_papers_are_processed_and_files_are_kept(work):
    with pytest.raises(KeyboardInterrupt):
        work.finish(work.start(), Screener(stop_on="PMC2"))
    before = work.audits()
    assert len(before) == 1

    run = work.resume()
    assert [i.identifier for i in run.pending()] == ["PMC2", "PMC3"]
    screener = Screener()
    work.finish(run, screener)
    assert screener.seen == ["PMC2", "PMC3"]
    after = work.audits()
    assert len(after) == 3
    assert before.items() <= after.items()
    assert "INCOMPLETE" not in work.summary() and "| audited | 3 |" in work.summary()


def test_interrupted_run_has_a_summary_that_says_so(work):
    with pytest.raises(KeyboardInterrupt):
        work.finish(work.start(), Screener(stop_on="PMC2"))
    text = work.summary()
    assert "INCOMPLETE" in text and "2 of 3" in text and f"resume {RUN_ID}" in text
    assert "| pending | 2 |" in text


def test_screener_that_cannot_continue_leaves_papers_pending(work):
    screener = Screener(stop_on="PMC2", error=ScreenerUnavailable("usage limit reached"))
    with pytest.raises(ScreenerUnavailable):
        work.finish(work.start(), screener)
    assert [i.identifier for i in work.resume().pending()] == ["PMC2", "PMC3"]
    assert len(work.audits()) == 1


def test_interruption_between_writing_a_file_and_saving_state(work, monkeypatch):
    run = work.start()
    save = pipeline._save

    def interrupted(run, state_dir):
        if run.items[1].outcome is not ItemOutcome.PENDING:
            raise KeyboardInterrupt
        save(run, state_dir)

    monkeypatch.setattr(pipeline, "_save", interrupted)
    with pytest.raises(KeyboardInterrupt):
        work.finish(run, Screener())
    monkeypatch.setattr(pipeline, "_save", save)
    before = work.audits()
    assert len(before) == 2

    run = work.resume()
    recovered = run.items[1]
    assert recovered.outcome is ItemOutcome.AUDITED and recovered.audit_file in before
    assert recovered.title == "A | title_1"
    screener = Screener()
    work.finish(run, screener)
    assert screener.seen == ["PMC3"] and len(work.audits()) == 3


def test_files_from_other_runs_or_cut_short_are_not_recovered(work):
    run = work.start()
    work.output.mkdir(exist_ok=True)
    (work.output / "20261229T093100Z-PMC1.md").write_text("- **Run**: 20200101T000000Z\n")
    (work.output / "20261229T093100Z-PMC2.md").write_text(f"- **Run**: {run.run_id[:-3]}")
    assert len(work.resume().pending()) == 3


def test_failed_write_leaves_no_partial_audit(work, monkeypatch):
    from grantworkflow import report

    class Broken(str):
        def encode(self, *args):
            raise KeyboardInterrupt

    monkeypatch.setattr(report, "render_audit", lambda *a, **k: Broken("x"))
    with pytest.raises(KeyboardInterrupt):
        work.finish(work.start(), Screener())
    assert work.audits() == {}


def test_finished_run_has_nothing_left(work):
    work.finish(work.start(), Screener())
    run = work.resume()
    assert run.pending() == [] and run.finished_at == NOW


@pytest.mark.parametrize("run_id", ["20200101T000000Z", "../secret", "", "nonsense"])
def test_unknown_run(work, run_id):
    with pytest.raises(UnknownRun):
        work.resume(run_id)


def test_unreadable_state(work):
    run = work.start()
    (work.state / f"run-{run.run_id}.json").write_text("")
    with pytest.raises(UnknownRun, match="read"):
        work.resume()


def test_model_is_remembered(work):
    work.start(model="opus")
    assert work.resume().model == "opus"


def test_older_state_files_still_load():
    old = Run("x", Criteria("q", ("pmc",), 1), NOW).to_json().replace('"model": null', '"extra": 1')
    assert Run.from_json(old).model is None


def test_locked_summary_does_not_stop_the_run(work, monkeypatch):
    # On Windows a summary open in some programs cannot be replaced.
    real, failures = pipeline.write_summary, iter([True, True, False, False, False])

    def locked(folder, run):
        if next(failures):
            raise PermissionError("in use")
        return real(folder, run)

    monkeypatch.setattr(pipeline, "write_summary", locked)
    work.finish(work.start(), Screener())
    assert "| audited | 3 |" in work.summary()
