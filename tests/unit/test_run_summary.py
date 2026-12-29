import re
from dataclasses import replace

from conftest import NOW
from grantworkflow.models import Criteria, ItemOutcome, Run, RunItem
from grantworkflow.report import render_summary, write_summary

RUN = Run(
    "20261229T093000Z",
    Criteria("scent | giving", ("pmc", "pnas"), 10, "2020", None),
    NOW,
    [
        RunItem("PMC1", "A | <b>title</b>", ("pmc", "pnas"), ItemOutcome.AUDITED, None, "a.md"),
        RunItem("PMC2", None, ("pmc",), ItemOutcome.NOT_RETRIEVED, "not in the dataset"),
        RunItem("PMC3", "Third", ("pnas",), ItemOutcome.AUDITED, None, "c.md"),
    ],
    NOW,
    problems=["pnas: portal is down"],
    notes=["pmc: 607 papers matched"],
)


def row(text, start):
    return next(line for line in text.splitlines() if line.startswith(f"| {start} "))


def test_criteria_and_times():
    text = render_summary(RUN)
    for expected in ["20261229T093000Z", r"scent \| giving", "pmc, pnas", "2020", "10", "2026-12-29 09:30 UTC"]:
        assert expected in text
    assert "for human review" in text


def test_every_paper_has_a_row():
    text = render_summary(RUN)
    first = row(text, "PMC1")
    assert r"A \| \<b\>title\</b\>" in first and "pmc, pnas" in first and "[a.md](a.md)" in first
    second = row(text, "PMC2")
    assert "not retrieved" in second and "not in the dataset" in second and "not stated" in second
    assert len({len(re.findall(r"(?<!\\)\|", row(text, p))) for p in ("PMC1", "PMC2", "PMC3")}) == 1


def test_counts():
    text = render_summary(RUN)
    assert "| audited | 2 |" in text and "| not retrieved | 1 |" in text
    assert "| failed | 0 |" in text and "| Total | 3 |" in text


def test_problems_and_notes_are_shown():
    text = render_summary(RUN)
    assert "pnas: portal is down" in text and "607 papers matched" in text


def test_no_papers():
    text = render_summary(Run("x", RUN.criteria, NOW, [], NOW))
    assert "No papers matched" in text


def test_single_paper():
    run = Run("x", Criteria("10.9999/a", ("pmc",), 1, single_paper=True), NOW, [RunItem("PMC1")], NOW)
    text = render_summary(run)
    assert "**Paper requested**: 10.9999/a" in text and "Query" not in text


def test_a_run_updates_its_own_summary(tmp_path):
    unfinished = replace(RUN, finished_at=None)
    path = write_summary(tmp_path / "audits", unfinished)
    assert path.name == "run-20261229T093000Z.md"
    assert "INCOMPLETE" in path.read_text("utf-8")
    assert write_summary(tmp_path / "audits", RUN) == path
    assert "INCOMPLETE" not in path.read_text("utf-8")
    assert [p.name for p in path.parent.iterdir()] == [path.name]


def test_new_fields_survive_saving():
    assert Run.from_json(RUN.to_json()) == RUN
