"""Command line. Arguments and exit codes are fixed in contracts/cli.md."""

import argparse
import logging
import os
import shutil
import sys
from pathlib import Path

from grantworkflow.awards.nih import NihReporter
from grantworkflow.awards.nsf import NsfAwards
from grantworkflow.awards.usaspending import UsaSpending
from grantworkflow.http import HttpClient
from grantworkflow.models import ItemOutcome, RunItem
from grantworkflow.papers.pmc import InvalidIdentifier, PmcSource, parse_identifier
from grantworkflow.pipeline import audit_paper
from grantworkflow.screening import ClaudeScreener

OUTPUT_DIR = Path("paper_audits")
SKILL = Path(".claude/skills/x1/SKILL.md")

OK, INCOMPLETE, CANNOT_START = 0, 1, 3  # argparse itself exits with 2


def _identifier(value: str) -> str:
    try:
        parse_identifier(value)
    except InvalidIdentifier as error:
        raise argparse.ArgumentTypeError(str(error)) from None
    return value


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="grantworkflow",
        description="Link papers to US federal awards and screen them for questionable practices.",
    )
    commands = parser.add_subparsers(dest="command", required=True)
    audit = commands.add_parser("audit", help="audit one paper")
    audit.add_argument("paper", type=_identifier, help="a PMCID, DOI, or article web address")
    audit.add_argument("--model", help="Claude model to use (default: your Claude Code setting)")
    return parser


def _startup_problem() -> str | None:
    if not SKILL.is_file():
        return f"{SKILL.as_posix()} was not found. Run this from the project folder."
    if shutil.which("claude") is None:
        return "Claude Code was not found. Install it and sign in, then try again."
    return None


def _describe(item: RunItem) -> str:
    parts = [item.identifier, str(item.outcome)]
    if item.audit_file:
        parts.append((OUTPUT_DIR / item.audit_file).as_posix())
    if item.reason:
        parts.append(item.reason)
    return " | ".join(parts)


def main(argv: list[str] | None = None) -> int:
    arguments = _parser().parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        # Windows consoles may not be able to show every character in a title.
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    logging.basicConfig(level=logging.INFO, format="%(message)s", stream=sys.stderr)

    if problem := _startup_problem():
        print(problem, file=sys.stderr)
        return CANNOT_START

    http = HttpClient(
        OUTPUT_DIR / ".cache",
        contact=os.environ.get("GRANTWORKFLOW_CONTACT"),
        ncbi_api_key=os.environ.get("NCBI_API_KEY"),
    )
    try:
        item = audit_paper(
            arguments.paper,
            source=PmcSource(http),
            award_sources=[NihReporter(http), NsfAwards(http), UsaSpending(http)],
            screener=ClaudeScreener(SKILL, model=arguments.model),
            output_dir=OUTPUT_DIR,
        )
    finally:
        http.close()
    print(_describe(item))
    return OK if item.outcome is ItemOutcome.AUDITED else INCOMPLETE
