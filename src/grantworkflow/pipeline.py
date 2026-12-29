"""The order of work for one paper: retrieve, check awards, screen, write."""

import logging
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from pathlib import Path

from grantworkflow.awards.base import AwardSource
from grantworkflow.grants import find_references
from grantworkflow.matching import resolve
from grantworkflow.models import (
    CouldNotAssess,
    ItemOutcome,
    NotAvailable,
    Paper,
    RunItem,
    Screening,
    SourceDown,
)
from grantworkflow.papers.pmc import PmcSource
from grantworkflow.report import find_gaps, write_audit
from grantworkflow.screening import Screener, check_quotes

logger = logging.getLogger(__name__)


def audit_paper(
    identifier: str,
    *,
    source: PmcSource,
    award_sources: Sequence[AwardSource],
    screener: Screener,
    output_dir: Path,
    now: Callable[[], datetime] = lambda: datetime.now(UTC),
) -> RunItem:
    """Audit one paper. Problems are recorded in the result, never raised."""
    item = RunItem(identifier)
    try:
        logger.info("Retrieving %s", identifier)
        paper = source.fetch(identifier)
        item.identifier = paper.pmcid
        item.title = paper.title
        item.source_names = paper.source_names

        references = find_references(paper)
        logger.info("Checking %d grant reference(s)", len(references))
        references = tuple(resolve(r, paper, award_sources) for r in references)

        logger.info("Screening %s", paper.pmcid)
        screening = _screen(paper, screener)

        path = write_audit(output_dir, paper, references, screening, now())
        item.audit_file = path.name
        gaps = find_gaps(references, screening)
        item.outcome = ItemOutcome.AUDITED_WITH_GAPS if gaps else ItemOutcome.AUDITED
        item.reason = "; ".join(gaps) or None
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
    except CouldNotAssess as error:
        return Screening(not_assessed_reason=error.reason)
