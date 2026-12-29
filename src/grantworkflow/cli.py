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
from grantworkflow.models import (
    Criteria,
    ItemOutcome,
    Run,
    RunItem,
    ScreenerUnavailable,
    SourceDown,
)
from grantworkflow.papers.pmc import (
    SOURCES,
    InvalidIdentifier,
    InvalidQuery,
    PmcSource,
    parse_identifier,
)
from grantworkflow.pipeline import (
    UnknownRun,
    audit_paper,
    finish_run,
    resume_run,
    start_audit,
    start_run,
)
from grantworkflow.screening import ClaudeScreener

OUTPUT_DIR = Path("paper_audits")
STATE_DIR = OUTPUT_DIR / ".cache"
SKILL = Path(".claude/skills/x1/SKILL.md")

OK, INCOMPLETE, INVALID, CANNOT_START = 0, 1, 2, 3  # argparse also exits with 2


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
    run = commands.add_parser("run", help="search for papers and audit each one")
    run.add_argument("query", help='topic in quotation marks, such as "social priming[title]". Without a tag such as [title], '
        "PMC looks for each word anywhere in the paper",)
    run.add_argument(
        "--source",
        action="append",
        choices=list(SOURCES),
        help="where to search; can be repeated (default: all)",
    )
    run.add_argument("--from", dest="date_from", metavar="DATE", help="YYYY, YYYY-MM or YYYY-MM-DD")
    run.add_argument("--to", dest="date_to", metavar="DATE", help="YYYY, YYYY-MM or YYYY-MM-DD")
    run.add_argument("--limit", type=int, default=10, help="most papers to audit (default: 10)")
    for command in (audit, run):
        command.add_argument(
            "--model", help="Claude model to use (default: your Claude Code setting)"
        )
    resume = commands.add_parser("resume", help="continue a run that stopped")
    resume.add_argument("run_id", help="the ID in the name of the run summary file")
    return parser


def _criteria(parser: argparse.ArgumentParser, arguments: argparse.Namespace) -> Criteria:
    try:
        return Criteria(
            arguments.query,
            tuple(dict.fromkeys(arguments.source or SOURCES)),
            arguments.limit,
            arguments.date_from,
            arguments.date_to,
        )
    except ValueError as error:
        parser.error(str(error))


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
    parser = _parser()
    arguments = parser.parse_args(argv)
    criteria = _criteria(parser, arguments) if arguments.command == "run" else None
    for stream in (sys.stdout, sys.stderr):
        # Windows consoles may not be able to show every character in a title.
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    logging.basicConfig(level=logging.INFO, format="%(message)s", stream=sys.stderr)

    if problem := _startup_problem():
        print(problem, file=sys.stderr)
        return CANNOT_START

    http = HttpClient(
        STATE_DIR,
        contact=os.environ.get("GRANTWORKFLOW_CONTACT"),
        ncbi_api_key=os.environ.get("NCBI_API_KEY"),
    )
    try:
        if criteria:
            sources = [PmcSource(http, name) for name in criteria.sources]
            run = start_run(criteria, sources, STATE_DIR, model=arguments.model)
        elif arguments.command == "audit":
            run = start_audit(arguments.paper, STATE_DIR, model=arguments.model)
        else:
            run = resume_run(arguments.run_id, OUTPUT_DIR, STATE_DIR)
            if run.finished_at:
                print(f"Run {run.run_id} has already finished.", file=sys.stderr)
        return _process(run, http)
    except (InvalidQuery, UnknownRun) as error:
        print(error, file=sys.stderr)
        return INVALID
    except SourceDown as error:
        print(f"No source could be searched. {error.reason}", file=sys.stderr)
        return CANNOT_START
    except KeyboardInterrupt:
        print("Stopped before any paper was processed.", file=sys.stderr)
        return CANNOT_START
    finally:
        http.close()


def _process(run: Run, http: HttpClient) -> int:
    source = PmcSource(http)
    award_sources = [NihReporter(http), NsfAwards(http), UsaSpending(http)]
    screener = ClaudeScreener(SKILL, model=run.model)

    def audit(item: RunItem) -> RunItem:
        return audit_paper(
            item.identifier,
            source=source,
            source_names=item.source_names,
            award_sources=award_sources,
            screener=screener,
            output_dir=OUTPUT_DIR,
            run_id=run.run_id,
        )

    if not run.finished_at:
        logging.info("Run %s: %d paper(s) to audit", run.run_id, len(run.pending()))
        try:
            finish_run(
                run,
                audit,
                OUTPUT_DIR,
                STATE_DIR,
                on_done=lambda item: print(_describe(item), flush=True),
            )
        except (KeyboardInterrupt, ScreenerUnavailable, OSError) as error:
            print(
                f"Stopped. {error}\nFinished audits are kept. To continue:\n"
                f"  uv run grantworkflow resume {run.run_id}",
                file=sys.stderr,
            )
            return CANNOT_START
    print((OUTPUT_DIR / f"run-{run.run_id}.md").as_posix())
    complete = all(item.outcome is ItemOutcome.AUDITED for item in run.items)
    return OK if complete and not run.problems else INCOMPLETE
