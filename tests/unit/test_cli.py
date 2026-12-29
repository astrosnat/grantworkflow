import pytest

from grantworkflow import cli
from grantworkflow.models import (
    ItemOutcome,
    RunItem,
    ScreenerUnavailable,
    SearchResult,
    SourceDown,
)
from grantworkflow.papers.pmc import InvalidQuery


@pytest.fixture
def project(tmp_path, monkeypatch):
    """A project folder with the skill installed and Claude Code apparently present."""
    monkeypatch.chdir(tmp_path)
    skill = tmp_path / ".claude/skills/x1/SKILL.md"
    skill.parent.mkdir(parents=True)
    skill.write_text("skill", encoding="utf-8")
    monkeypatch.setattr(cli.shutil, "which", lambda name: "claude")
    return tmp_path


@pytest.fixture
def audited(monkeypatch):
    """Replace the audit itself and record how it was called."""
    calls = []

    def set_outcome(outcome, reason=None, audit_file="a.md"):
        def fake(identifier, **options):
            calls.append((identifier, options))
            return RunItem(identifier, "Title – β", ("pmc",), outcome, reason, audit_file)

        monkeypatch.setattr(cli, "audit_paper", fake)
        return calls

    return set_outcome


def test_audit_success(project, audited, capsys):
    calls = audited(ItemOutcome.AUDITED)
    assert cli.main(["audit", "PMC1", "--model", "opus"]) == 0
    out = capsys.readouterr().out
    assert "PMC1" in out and "audited" in out and "a.md" in out
    assert calls[0][1]["screener"].model == "opus"


@pytest.mark.parametrize(
    "outcome", [ItemOutcome.AUDITED_WITH_GAPS, ItemOutcome.NOT_RETRIEVED, ItemOutcome.FAILED]
)
def test_incomplete_audit_exits_1_with_the_reason(project, audited, capsys, outcome):
    audited(outcome, "portal is down", None)
    assert cli.main(["audit", "PMC1"]) == 1
    captured = capsys.readouterr()
    assert "portal is down" in captured.out + captured.err


@pytest.mark.parametrize("arguments", [[], ["audit"], ["audit", "nonsense"], ["audit", "PMC1", "--bad"]])
def test_invalid_arguments_exit_2(project, audited, arguments):
    calls = audited(ItemOutcome.AUDITED)
    with pytest.raises(SystemExit) as stop:
        cli.main(arguments)
    assert stop.value.code == 2
    assert calls == []


def test_missing_claude_exits_3(project, audited, monkeypatch, capsys):
    calls = audited(ItemOutcome.AUDITED)
    monkeypatch.setattr(cli.shutil, "which", lambda name: None)
    assert cli.main(["audit", "PMC1"]) == 3
    assert "Claude Code" in capsys.readouterr().err
    assert calls == []


def test_missing_skill_exits_3(project, audited, capsys):
    calls = audited(ItemOutcome.AUDITED)
    (project / ".claude/skills/x1/SKILL.md").unlink()
    assert cli.main(["audit", "PMC1"]) == 3
    assert "project folder" in capsys.readouterr().err
    assert calls == []


def test_audit_writes_a_summary(project, audited, capsys):
    audited(ItemOutcome.AUDITED)
    cli.main(["audit", "PMC1"])
    [summary] = project.glob("paper_audits/run-*.md")
    assert capsys.readouterr().out.splitlines()[-1].endswith(summary.name)


# --- run ---


@pytest.fixture
def search(monkeypatch):
    """Replace the search and record the criteria each source was given."""
    asked = []

    def set_answer(*identifiers, error=None):
        def fake(self, criteria):
            asked.append((self.name, criteria))
            if error:
                raise error
            return SearchResult(identifiers, len(identifiers))

        monkeypatch.setattr(cli.PmcSource, "search", fake)
        return asked

    return set_answer


def test_run_defaults(project, audited, search, capsys):
    calls, asked = audited(ItemOutcome.AUDITED), search("PMC1", "PMC2")
    assert cli.main(["run", "social priming"]) == 0
    assert [name for name, _ in asked] == ["pmc", "pnas"]
    criteria = asked[0][1]
    assert (criteria.query, criteria.limit) == ("social priming", 10)
    assert (criteria.date_from, criteria.date_to) == (None, None)
    assert [c[0] for c in calls] == ["PMC1", "PMC2"]
    lines = capsys.readouterr().out.splitlines()
    assert len(lines) == 3 and "run-" in lines[-1]


def test_run_options(project, audited, search):
    calls, asked = audited(ItemOutcome.AUDITED), search("PMC1")
    options = ["--source", "pnas", "--from", "2020", "--to", "2021-03", "--limit", "3", "--model", "opus"]
    assert cli.main(["run", "x", *options]) == 0
    [(name, criteria)] = asked
    assert (name, criteria.sources, criteria.limit) == ("pnas", ("pnas",), 3)
    assert (criteria.date_from, criteria.date_to) == ("2020", "2021-03")
    assert calls[0][1]["screener"].model == "opus"


def test_repeated_source_is_searched_once(project, audited, search):
    audited(ItemOutcome.AUDITED)
    asked = search("PMC1")
    cli.main(["run", "x", "--source", "pnas", "--source", "pnas"])
    assert len(asked) == 1


def test_run_that_matches_nothing_exits_0(project, audited, search):
    audited(ItemOutcome.AUDITED)
    search()
    assert cli.main(["run", "x"]) == 0


def test_run_with_an_incomplete_paper_exits_1(project, audited, search):
    audited(ItemOutcome.NOT_RETRIEVED, "missing", None)
    search("PMC1")
    assert cli.main(["run", "x"]) == 1


def test_run_with_one_source_down_exits_1(project, audited, monkeypatch):
    audited(ItemOutcome.AUDITED)

    def fake(self, criteria):
        if self.name == "pmc":
            raise SourceDown("down")
        return SearchResult(("PMC1",), 1)

    monkeypatch.setattr(cli.PmcSource, "search", fake)
    assert cli.main(["run", "x"]) == 1


def test_run_with_every_source_down_exits_3(project, audited, search, capsys):
    calls = audited(ItemOutcome.AUDITED)
    search(error=SourceDown("portal is down"))
    assert cli.main(["run", "x"]) == 3
    assert "portal is down" in capsys.readouterr().err
    assert calls == []


def test_query_the_source_rejects_exits_2(project, audited, search, capsys):
    calls = audited(ItemOutcome.AUDITED)
    search(error=InvalidQuery("unknown words: zzqq"))
    assert cli.main(["run", "x"]) == 2
    assert "zzqq" in capsys.readouterr().err
    assert calls == []


@pytest.mark.parametrize(
    "arguments",
    [
        [],
        [" "],
        ["x", "--limit", "0"],
        ["x", "--limit", "many"],
        ["x", "--source", "elsewhere"],
        ["x", "--from", "2020-13"],
        ["x", "--from", "2021", "--to", "2020"],
    ],
)
def test_invalid_run_arguments_exit_2(project, audited, search, arguments):
    audited(ItemOutcome.AUDITED)
    asked = search("PMC1")
    with pytest.raises(SystemExit) as stop:
        cli.main(["run", *arguments])
    assert stop.value.code == 2
    assert asked == []


# --- resume ---


@pytest.fixture
def stopped(project, monkeypatch, search, capsys):
    """A run of two papers that stopped during the second. Returns its exit code, id and messages."""

    def stop(error):
        def fake(identifier, **options):
            if identifier == "PMC2":
                raise error
            return RunItem(identifier, "T", ("pmc",), ItemOutcome.AUDITED, None, "a.md")

        monkeypatch.setattr(cli, "audit_paper", fake)
        search("PMC1", "PMC2")
        code = cli.main(["run", "x", "--model", "opus"])
        [summary] = project.glob("paper_audits/run-*.md")
        return code, summary.stem.removeprefix("run-"), capsys.readouterr().err

    return stop


@pytest.mark.parametrize(
    "error", [KeyboardInterrupt(), ScreenerUnavailable("usage limit reached"), OSError("disk full")]
)
def test_stopped_run_exits_3_and_says_how_to_continue(stopped, error):
    code, run_id, messages = stopped(error)
    assert code == 3
    assert f"grantworkflow resume {run_id}" in messages
    assert str(error) in messages


def test_resume_processes_the_rest_with_the_same_model(stopped, audited, capsys):
    _, run_id, _ = stopped(KeyboardInterrupt())
    calls = audited(ItemOutcome.AUDITED)
    assert cli.main(["resume", run_id]) == 0
    [(identifier, options)] = calls
    assert identifier == "PMC2" and options["run_id"] == run_id
    assert options["screener"].model == "opus"
    assert capsys.readouterr().out.splitlines()[-1].endswith(f"run-{run_id}.md")


def test_resume_a_finished_run(stopped, audited, capsys):
    _, run_id, _ = stopped(KeyboardInterrupt())
    calls = audited(ItemOutcome.AUDITED)
    cli.main(["resume", run_id])
    assert cli.main(["resume", run_id]) == 0
    assert len(calls) == 1
    assert "already finished" in capsys.readouterr().err


@pytest.mark.parametrize("run_id", ["20200101T000000Z", "../x"])
def test_resume_an_unknown_run_exits_2(project, audited, capsys, run_id):
    calls = audited(ItemOutcome.AUDITED)
    assert cli.main(["resume", run_id]) == 2
    assert "run" in capsys.readouterr().err
    assert calls == []
