import pytest

from grantworkflow import cli
from grantworkflow.models import ItemOutcome, RunItem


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
