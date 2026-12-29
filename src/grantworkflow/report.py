"""Write audit files. The layout is fixed in contracts/output-files.md."""

import re
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path

from grantworkflow.models import (
    Award,
    AwardStatus,
    GrantReference,
    Paper,
    Practice,
    PracticeOutcome,
    Screening,
)

_NOT_STATED = "not stated"


def _safe(text: object) -> str:
    """One line of outside text that cannot act as Markdown or HTML."""
    line = " ".join(str(text or _NOT_STATED).split())
    line = re.sub(r"([\\`*_\[\]<>|#~&])", r"\\\1", line)
    # Marks that matter only at the start of a line.
    line = re.sub(r"^([-+=])", r"\\\1", line)
    return re.sub(r"^(\d+)([.)])(?=\s|$)", r"\1\\\2", line)


def _stamp(moment: datetime) -> str:
    return moment.strftime("%Y-%m-%d %H:%M UTC")


def find_gaps(references: Sequence[GrantReference], screening: Screening) -> list[str]:
    """Lookups and screening that failed. These make an audit incomplete."""
    gaps = [
        f"Award {_safe(r.printed)}: {_safe(r.status_reason)}"
        for r in references
        if r.status is AwardStatus.COULD_NOT_CHECK
    ]
    if not screening.complete:
        gaps.append(f"QRP screening: {_safe(screening.not_assessed_reason)}")
    return gaps


def render_audit(
    paper: Paper, references: Sequence[GrantReference], screening: Screening, audited_at: datetime
) -> str:
    sections = [
        f"# Paper Audit: {_safe(paper.title)}",
        "> Automated screening for human review. Indicators are not findings of misconduct.",
        *_paper_section(paper, audited_at),
        *_awards_section(references),
        *_evidence_section(screening),
        *_gaps_section(references, screening),
        *_method_section(screening),
    ]
    return "\n\n".join(sections) + "\n"


def _bullets(pairs) -> str:
    return "\n".join(f"- **{name}**: {value}" for name, value in pairs)


def _table(header: Sequence[str], rows: Sequence[Sequence[str]]) -> str:
    lines = [header, ["---"] * len(header), *rows]
    return "\n".join("| " + " | ".join(line) + " |" for line in lines)


def _paper_section(paper: Paper, audited_at: datetime):
    notices = [_safe(n) for n in paper.notices]
    if paper.retracted:
        notices.insert(0, "RETRACTED")
    yield "## Paper"
    yield _bullets(
        [
            ("Title", _safe(paper.title)),
            ("Authors", _safe(", ".join(paper.authors))),
            ("PMCID", f"{paper.pmcid} (version {paper.version})"),
            ("DOI", _safe(paper.doi)),
            ("Published", _safe(paper.published)),
            ("Source", f"<{paper.source_url}>"),
            ("Licence", _safe(paper.licence)),
            ("Notices", "; ".join(notices) or "None"),
            ("Audited", _stamp(audited_at)),
        ]
    )


def _awards_section(references: Sequence[GrantReference]):
    yield "## Awards"
    if not references:
        yield "No reference found."
        return
    rows = []
    for reference in references:
        award = reference.awards[0] if len(reference.awards) == 1 else None
        record, retrieved = "None", "Not applicable"
        if award:
            record, retrieved = _record(award), _stamp(award.retrieved_at)
        elif reference.awards:
            record = f"{len(reference.awards)} records, listed below"
        rows.append(
            [_safe(reference.printed), _agency(reference), str(reference.status), record, retrieved]
        )
    yield _table(
        ["Award reference (as printed)", "Agency", "Status", "Official record", "Retrieved"], rows
    )
    for reference in references:
        yield f"### {_safe(reference.printed)}"
        details = [
            ("Status", str(reference.status)),
            ("Reason" if reference.status is not AwardStatus.VERIFIED else "Notes",
             _safe(reference.status_reason or "None")),
            ("Funder as printed", _safe(reference.funder_printed)),
            ("Normalized number", _safe(reference.normalized or "None")),
            *(("Found in", f"{_safe(m.location)}, printed as {_safe(m.printed)}")
              for m in reference.mentions),
        ]  # fmt: skip
        yield _bullets(details)
        for award in reference.awards:
            yield _bullets(
                [
                    ("Record source", _record(award)),
                    ("Award number", f"{_safe(award.award_number)} ({award.agency})"),
                    ("Award title", _safe(award.title)),
                    ("Recipient", _safe(award.recipient)),
                    ("Investigators", _safe(", ".join(award.investigators))),
                    ("Dates", f"{award.start or _NOT_STATED} to {award.end or _NOT_STATED}"),
                    ("Retrieved", _stamp(award.retrieved_at)),
                ]
            )


def _agency(reference: GrantReference) -> str:
    return str(reference.agency) if reference.agency else _safe(reference.funder_printed)


def _record(award: Award) -> str:
    return f"{award.record_source}: <{award.record_url}>"


def _evidence_section(screening: Screening):
    yield "## QRP Evidence"
    outcomes = {r.practice: r.outcome for r in screening.results}
    unknown = PracticeOutcome.COULD_NOT_ASSESS
    yield _table(
        ["Practice", "Result"], [[str(p), str(outcomes.get(p, unknown))] for p in Practice]
    )
    flagged = [r for r in screening.results if r.indicators]
    if not screening.complete:
        yield "The paper was not screened. See Checks Not Completed."
    elif not flagged:
        yield "No indicators were identified."
    for result in flagged:
        for indicator in result.indicators:
            yield f"### {indicator.practice}: {indicator.severity}"
            yield f"> {_safe(indicator.quote)}"
            yield _bullets(
                [
                    ("Location", _safe(indicator.location)),
                    ("Reasoning", _safe(indicator.reasoning)),
                    ("Overall for this practice", _safe(result.explanation)),
                ]
            )


def _gaps_section(references: Sequence[GrantReference], screening: Screening):
    yield "## Checks Not Completed"
    gaps = find_gaps(references, screening) + [
        f"Screening for {r.practice}: {_safe(r.explanation)}"
        for r in screening.results
        if r.outcome is PracticeOutcome.COULD_NOT_ASSESS
    ]
    yield "\n".join(f"- {gap}" for gap in gaps) or "None"


def _method_section(screening: Screening):
    yield "## Method"
    if not screening.complete:
        yield "No screening was completed."
        return
    yield _bullets(
        [
            ("Skill version (SHA-256)", screening.skill_hash),
            ("Model", _safe(screening.model)),
            ("Screened", _stamp(screening.screened_at)),
            ("Quotes discarded because they were not in the paper", screening.discarded_quotes),
        ]
    )


def write_audit(
    folder: Path,
    paper: Paper,
    references: Sequence[GrantReference],
    screening: Screening,
    audited_at: datetime,
) -> Path:
    """Write a new file. An existing file is never opened for writing."""
    text = render_audit(paper, references, screening, audited_at)
    folder.mkdir(parents=True, exist_ok=True)
    stem = f"{audited_at.strftime('%Y%m%dT%H%M%SZ')}-{paper.pmcid}"
    attempt = 1
    while True:
        path = folder / (f"{stem}.md" if attempt == 1 else f"{stem}-{attempt}.md")
        try:
            with path.open("x", encoding="utf-8", newline="\n") as file:
                file.write(text)
            return path
        except FileExistsError:
            attempt += 1
