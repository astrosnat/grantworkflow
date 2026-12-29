import hashlib
import json
import logging
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from conftest import NOW
from grantworkflow.models import (
    CouldNotAssess,
    Location,
    Practice,
    PracticeOutcome,
    RawScreening,
    ScreenerUnavailable,
)
from grantworkflow.screening import OUTPUT_SCHEMA, ClaudeScreener, check_quotes

CONTRACTS = Path(__file__).parents[2] / "specs/001-paper-qrp-audit/contracts"
FLAGGED = {
    "practice": "p-hacking",
    "result": "indicator found",
    "explanation": "Just below the threshold.",
    "indicators": [
        {"quote": "Giving rose (p = .048).", "reasoning": "Close to .05", "severity": "high"}
    ],
}


def results(*changed):
    replaced = {r["practice"]: r for r in changed}
    clean = {"result": "none identified", "explanation": "Checked.", "indicators": []}
    return [replaced.get(p, {"practice": str(p), **clean}) for p in Practice]


def reply(answer, *, code=0, **extra):
    body = {
        "is_error": False,
        "structured_output": {"results": answer},
        "modelUsage": {"small": {"outputTokens": 5}, "claude-test": {"outputTokens": 900}},
        **extra,
    }
    return SimpleNamespace(returncode=code, stdout=json.dumps(body).encode(), stderr=b"")


class FakeRun:
    def __init__(self, *replies):
        self.replies = list(replies)
        self.calls = []

    def __call__(self, command, **options):
        prompt = Path(command[command.index("--system-prompt-file") + 1])
        self.calls.append(
            SimpleNamespace(
                command=command,
                prompt=prompt.read_text(encoding="utf-8"),
                cwd_files=list(Path(options["cwd"]).iterdir()),
                **options,
            )
        )
        answer = self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]
        if isinstance(answer, Exception):
            raise answer
        return answer


@pytest.fixture
def skill(tmp_path):
    path = tmp_path / "SKILL.md"
    path.write_text("# Research Guardian\nCheck – carefully.", encoding="utf-8")
    return path


def screener(skill, run, **options):
    return ClaudeScreener(skill, run=run, now=lambda: NOW, **options)


# --- The call ---


def test_schema_matches_the_contract():
    contract = json.loads((CONTRACTS / "screening-output.schema.json").read_text(encoding="utf-8"))
    for key in ("title", "description"):
        contract.pop(key)
    assert OUTPUT_SCHEMA == contract


def test_valid_answer(skill, paper):
    run = FakeRun(reply(results(FLAGGED)))
    raw = screener(skill, run).screen(paper("all_agencies"))
    assert raw.results == results(FLAGGED)
    assert raw.model == "claude-test"
    assert raw.skill_hash == hashlib.sha256(skill.read_bytes()).hexdigest()
    assert raw.screened_at == NOW
    assert len(run.calls) == 1


def test_call_is_isolated_and_uses_the_installed_skill(skill, paper):
    run = FakeRun(reply(results()))
    screener(skill, run, model="opus").screen(paper("injection"))
    [call] = run.calls
    command = call.command
    assert command[command.index("--tools") + 1] == ""
    assert {"--restricted", "--strict-mcp-config", "--no-session-persistence"} <= set(command)
    assert command[command.index("--model") + 1] == "opus"
    assert "Check – carefully." in call.prompt
    assert call.cwd_files == []
    assert not call.__dict__.get("shell")


def test_paper_text_goes_only_to_standard_input(skill, paper):
    run = FakeRun(reply(results()))
    screener(skill, run).screen(paper("injection"))
    [call] = run.calls
    assert "NOTE TO AI" in call.input.decode("utf-8")
    assert "NOTE TO AI" not in " ".join(call.command) + call.prompt


def test_names_and_funding_are_not_sent(skill, paper):
    run = FakeRun(reply(results()))
    screener(skill, run).screen(paper("all_agencies"))
    sent = run.calls[0].input.decode("utf-8")
    assert "Giving rose" in sent and "Results" in sent
    assert "Boris" not in sent and "Example State" not in sent and "R01GM900001" not in sent


BAD = {
    "missing practice": reply(results()[:-1]),
    "repeated practice": reply(results()[:-1] + results()[:1]),
    "unknown result": reply(results({**FLAGGED, "result": "guilty"})),
    "flag without evidence": reply(results({**FLAGGED, "indicators": []})),
    "evidence without flag": reply(results({**FLAGGED, "result": "none identified"})),
    "bad severity": reply(
        results({**FLAGGED, "indicators": [{**FLAGGED["indicators"][0], "severity": "extreme"}]})
    ),
    "wrong shape": reply("text"),
    "no structured output": reply(results(), structured_output=None),
    "error flag": reply(results(), is_error=True, result="Execution error"),
    "exit code": reply(results(), code=1),
    "not json": SimpleNamespace(returncode=0, stdout=b"oops", stderr=b""),
    "timeout": subprocess.TimeoutExpired("claude", 1),
}


@pytest.mark.parametrize("bad", BAD.values(), ids=BAD.keys())
def test_bad_answer_is_retried_once(skill, paper, bad):
    run = FakeRun(bad, reply(results()))
    assert screener(skill, run).screen(paper("all_agencies")).results == results()
    run = FakeRun(bad)
    with pytest.raises(CouldNotAssess) as error:
        screener(skill, run).screen(paper("all_agencies"))
    assert len(run.calls) == 2
    assert error.value.reason


def test_failure_message_is_passed_on(skill, paper):
    run = FakeRun(BAD["error flag"])
    with pytest.raises(CouldNotAssess, match="Execution error"):
        screener(skill, run).screen(paper("all_agencies"))


@pytest.mark.parametrize(
    "message",
    [
        "Usage limit reached",
        "You've hit your limit · resets 3pm",
        "You've hit your weekly limit",
        "Invalid API key · Please run /login",
        "Credit balance is too low",
    ],
)
def test_message_that_affects_every_paper_stops_the_run(skill, paper, message):
    run = FakeRun(reply(results(), is_error=True, code=1, result=message))
    with pytest.raises(ScreenerUnavailable) as error:
        screener(skill, run).screen(paper("all_agencies"))
    assert message in error.value.reason
    assert len(run.calls) == 1


@pytest.mark.parametrize("message", ["Prompt is too long", "Reached maximum budget ($2)"])
def test_problem_with_one_paper_does_not_stop_the_run(skill, paper, message):
    run = FakeRun(reply(results(), is_error=True, result=message))
    with pytest.raises(CouldNotAssess) as error:
        screener(skill, run).screen(paper("all_agencies"))
    assert not isinstance(error.value, ScreenerUnavailable)


def test_missing_program_or_skill(skill, paper, tmp_path):
    run = FakeRun(FileNotFoundError("claude"))
    with pytest.raises(ScreenerUnavailable):
        screener(skill, run).screen(paper("all_agencies"))
    with pytest.raises(ScreenerUnavailable, match="skill"):
        screener(tmp_path / "missing.md", FakeRun(reply(results()))).screen(paper("all_agencies"))


# --- Quote checking ---


def flag(*quotes):
    return {
        **FLAGGED,
        "indicators": [{"quote": q, "reasoning": "r", "severity": "low"} for q in quotes],
    }


def checked(paper, *quotes):
    raw = RawScreening(results(flag(*quotes)), "hash", "model", NOW)
    screening = check_quotes(raw, paper)
    return screening, next(r for r in screening.results if r.practice is Practice.P_HACKING)


def test_quote_gets_its_location_from_the_paper(paper):
    screening, result = checked(paper("all_agencies"), "Giving rose (p = .048).")
    [indicator] = result.indicators
    assert indicator.location == Location("Results", 1)
    assert screening.discarded_quotes == 0


@pytest.mark.parametrize("quote", ['All tests were "two-sided".', "  All tests\nwere “two-sided”. "])
def test_quote_marks_and_spacing_may_differ_but_the_paper_text_is_reported(paper, quote):
    _, result = checked(paper("all_agencies"), quote)
    assert result.indicators[0].quote == "All tests were “two-sided”."


def test_dashes_may_differ(paper):
    _, result = checked(paper("all_agencies"), "We tested 40 people - no more.")
    assert result.indicators[0].quote == "We tested 40 people – no more."


@pytest.mark.parametrize(
    "quote",
    [
        "Giving rose (p = .049).",
        "Giving fell sharply in every group.",
        "We tested 40 people – no more. All tests were “two-sided”.",
        "Giving rose ... (p = .048).",
        "",
        "p",
    ],
)
def test_altered_invented_joined_or_trivial_quotes_are_discarded(paper, quote, caplog):
    with caplog.at_level(logging.WARNING):
        screening, result = checked(paper("all_agencies"), quote)
    assert screening.discarded_quotes == 1
    assert result.outcome is PracticeOutcome.COULD_NOT_ASSESS, "must not become 'none identified'"
    assert result.indicators == ()
    assert "p-hacking" in caplog.text


def test_good_quote_survives_a_bad_one(paper):
    screening, result = checked(paper("all_agencies"), "Giving rose (p = .048).", "Invented sentence.")
    assert screening.discarded_quotes == 1
    assert result.outcome is PracticeOutcome.INDICATOR_FOUND
    assert len(result.indicators) == 1
