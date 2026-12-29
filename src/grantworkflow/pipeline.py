"""The order of work for one paper (retrieve, check awards, screen, write) and for a run of them."""

import logging
import os
import re
from collections.abc import Callable, Sequence
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

from grantworkflow.awards.base import AwardSource
from grantworkflow.grants import find_references
from grantworkflow.matching import resolve
from grantworkflow.models import (
    CouldNotAssess,
    Criteria,
    ItemOutcome,
    NotAvailable,
    Paper,
    Run,
    RunItem,
    ScreenerUnavailable,
    Screening,
    SourceDown,
)
from grantworkflow.papers.pmc import PmcSource
from grantworkflow.report import (
    find_gaps,
    read_result,
    review_notes,
    write_audit,
    write_summary,
)
from grantworkflow.screening import Screener, check_quotes

logger = logging.getLogger(__name__)

Clock = Callable[[], datetime]


class UnknownRun(ValueError):
    """There is no usable saved state for this run."""


def _utc_now() -> datetime:
    return datetime.now(UTC)


def audit_paper(
    identifier: str,
    *,
    source: PmcSource,
    award_sources: Sequence[AwardSource],
    screener: Screener,
    output_dir: Path,
    source_names: Sequence[str] = (),
    run_id: str | None = None,
    now: Clock = _utc_now,
) -> RunItem:
    """Audit one paper. Problems with the paper are recorded in the result, not raised.

    Only ScreenerUnavailable is raised, because it affects every paper.

    `source_names` are the searches that found the paper, if there was a search.
    """
    item = RunItem(identifier, source_names=tuple(source_names))
    try:
        logger.info("Retrieving %s", identifier)
        paper = source.fetch(identifier)
        if source_names:
            paper = replace(paper, source_names=tuple(source_names))
        item.identifier = paper.pmcid
        item.title = paper.title
        item.source_names = paper.source_names

        references = find_references(paper)
        logger.info("Checking %d grant reference(s)", len(references))
        references = tuple(resolve(r, paper, award_sources) for r in references)

        logger.info("Screening %s", paper.pmcid)
        screening = _screen(paper, screener)

        path = write_audit(output_dir, paper, references, screening, now(), run_id)
        item.audit_file = path.name
        item.review = review_notes(paper, references, screening)
        gaps = find_gaps(references, screening)
        item.outcome = ItemOutcome.AUDITED_WITH_GAPS if gaps else ItemOutcome.AUDITED
        item.reason = "; ".join(gaps) or None
    except ScreenerUnavailable:
        raise
    except (NotAvailable, SourceDown) as error:
        item.outcome, item.reason = ItemOutcome.NOT_RETRIEVED, error.reason
    except Exception as error:
        logger.exception("Unexpected problem with %s", identifier)
        item.outcome = ItemOutcome.FAILED
        item.reason = f"Unexpected problem ({type(error).__name__}): {error}"
    return item


def _screen(paper: Paper, screener: Screener) -> Screening:
    if not paper.has_body:
        return Screening(not_assessed_reason="Only an abstract is available")
    try:
        return check_quotes(screener.screen(paper), paper)
    except ScreenerUnavailable:
        raise
    except CouldNotAssess as error:
        return Screening(not_assessed_reason=error.reason)


# --- Runs ----------------------------------------------------------------------


def start_run(
    criteria: Criteria,
    sources: Sequence[PmcSource],
    state_dir: Path,
    *,
    model: str | None = None,
    now: Clock = _utc_now,
) -> Run:
    """Search and save the list of papers to audit. Raises SourceDown if every source fails."""
    started = now()
    found, problems, notes = [], [], []
    for source in sources:
        try:
            result = source.search(criteria)
        except SourceDown as error:
            logger.warning("%s: %s", source.name, error.reason)
            problems.append(f"{source.name}: {error.reason}")
            continue
        found.append((source.name, result.identifiers))
        notes.append(f"{source.name}: {result.total} papers matched")
        notes += [f"{source.name}: {note}" for note in result.notes]
    if not found:
        raise SourceDown("; ".join(problems))
    items = _combine(found, criteria.limit)
    run = Run("", criteria, started, items, problems=problems, notes=notes, model=model)
    return _create(run, state_dir)


def start_audit(
    identifier: str, state_dir: Path, *, model: str | None = None, now: Clock = _utc_now
) -> Run:
    """A run of one paper that was named directly."""
    criteria = Criteria(identifier, ("pmc",), 1, single_paper=True)
    return _create(Run("", criteria, now(), [RunItem(identifier)], model=model), state_dir)


def resume_run(run_id: str, output_dir: Path, state_dir: Path) -> Run:
    """Load a run. Papers whose audit file was written but not yet recorded are recognized."""
    # The pattern also keeps the name from pointing outside the folder.
    if not re.fullmatch(r"[0-9]{8}T[0-9]{6}Z(-[0-9]+)?", run_id):
        raise UnknownRun(f"Not a run ID: {run_id!r}")
    try:
        run = Run.from_json(_state_path(state_dir, run_id).read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise UnknownRun(f"There is no saved run {run_id}") from None
    except (OSError, ValueError, KeyError, TypeError):
        raise UnknownRun(f"The saved state of run {run_id} could not be read") from None

    if run.pending():
        recorded = {item.audit_file for item in run.items}
        written = (read_result(p, run_id) for p in sorted(output_dir.glob("*-PMC*.md")))
        found = {r.identifier: r for r in written if r and r.audit_file not in recorded}
        for index, item in enumerate(run.items):
            result = found.get(item.identifier)
            if run.criteria.single_paper and found:
                result = next(iter(found.values()))
            if result and item.outcome is ItemOutcome.PENDING:
                run.items[index] = replace(result, source_names=item.source_names or ("pmc",))
        _save(run, state_dir)
    return run


def finish_run(
    run: Run,
    audit: Callable[[RunItem], RunItem],
    output_dir: Path,
    state_dir: Path,
    *,
    now: Clock = _utc_now,
    on_done: Callable[[RunItem], None] = lambda item: None,
) -> Path:
    """Audit every pending paper, saving after each one, and keep the summary up to date.

    If this is interrupted, the summary says so and the run can be resumed.
    """
    _refresh_summary(run, output_dir)
    for index, item in enumerate(run.items):
        if item.outcome is not ItemOutcome.PENDING:
            continue
        run.items[index] = audit(item)
        _save(run, state_dir)
        _refresh_summary(run, output_dir)
        on_done(run.items[index])
    run.finished_at = now()
    path = write_summary(output_dir, run)
    _save(run, state_dir)
    return path


def _refresh_summary(run: Run, output_dir: Path) -> None:
    try:
        write_summary(output_dir, run)
    except OSError as error:
        # For example, open in a program that locks it. It is written again after the next paper.
        logger.warning("The run summary could not be updated: %s", error)


def _combine(found: Sequence[tuple[str, Sequence[str]]], limit: int) -> list[RunItem]:
    """Take from each source in turn up to the limit, listing each paper once."""
    names: dict[str, list[str]] = {}
    for source, identifiers in found:
        for identifier in identifiers:
            names.setdefault(identifier, []).append(source)
    ranked = sorted(
        (rank, order, identifier)
        for order, (_, identifiers) in enumerate(found)
        for rank, identifier in enumerate(identifiers)
    )
    chosen = list(dict.fromkeys(identifier for _, _, identifier in ranked))[:limit]
    return [RunItem(identifier, source_names=tuple(names[identifier])) for identifier in chosen]


def _create(run: Run, state_dir: Path) -> Run:
    """Give a new run its ID and save it."""
    state_dir.mkdir(parents=True, exist_ok=True)
    first = run_id = run.started_at.strftime("%Y%m%dT%H%M%SZ")
    attempt = 1
    while True:
        try:
            # Creating the file claims the name, even against another run started this second.
            _state_path(state_dir, run_id).open("x").close()
            break
        except FileExistsError:
            attempt += 1
            run_id = f"{first}-{attempt}"
    run.run_id = run_id
    _save(run, state_dir)
    return run


def _state_path(state_dir: Path, run_id: str) -> Path:
    return state_dir / f"run-{run_id}.json"


def _save(run: Run, state_dir: Path) -> None:
    path = _state_path(state_dir, run.run_id)
    # Written aside and moved, so an interruption cannot leave half a file.
    temporary = path.with_suffix(".partial")
    temporary.write_text(run.to_json(), encoding="utf-8")
    os.replace(temporary, path)
