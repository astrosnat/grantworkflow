"""Write audit files. The layout is fixed in contracts/output-files.md."""

import html
import os
import re
import textwrap
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path

from grantworkflow.models import (
    Award,
    AwardStatus,
    GrantReference,
    ItemOutcome,
    Paper,
    Practice,
    PracticeOutcome,
    Run,
    RunItem,
    Screening,
    Severity,
)

_NOT_STATED = "not stated"

# The BS score is explained to readers who may not know the research terms.
_PLAIN_NAMES = {
    Practice.P_HACKING: "trying different analyses until one gives an impressive result (p-hacking)",
    Practice.HARKING: "presenting an idea that came after the results as if it came first (HARKing)",
    Practice.SELECTIVE_REPORTING: "leaving out some of the results (selective reporting)",
    Practice.OPTIONAL_STOPPING: "stopping the study once the results looked good (optional stopping)",
    Practice.OUTCOME_SWITCHING: "changing what the study set out to measure (outcome switching)",
    Practice.SUSPICIOUS_ROUNDING: "rounding numbers in a flattering way (suspicious rounding)",
    Practice.CHERRY_PICKING: "highlighting only the most favorable results (cherry-picking)",
}
_SCORE_MEANINGS = {
    "high": "We found at least one serious warning sign, or several moderate ones."
    " Be cautious about relying on this paper by itself.",
    "medium": "We found two moderate warning signs. Read the details before relying on this paper.",
    "low": "We found few or no warning signs. This does not prove that the paper is right.",
    "not rated": "The paper did not give us enough information for a fair score."
    " This is neither good nor bad.",
}
_CHECKED = (PracticeOutcome.INDICATOR_FOUND, PracticeOutcome.NONE_IDENTIFIED)
_MIN_CHECKED = 3  # practices; with fewer, a low score would only mean that little was checked


def _safe(text: object) -> str:
    """One line of outside text that cannot act as Markdown or HTML."""
    line = " ".join(str(text or _NOT_STATED).split())
    line = re.sub(r"([\\`*_\[\]<>|#~&])", r"\\\1", line)
    # Marks that matter only at the start of a line.
    line = re.sub(r"^([-+=])", r"\\\1", line)
    return re.sub(r"^(\d+)([.)])(?=\s|$)", r"\1\\\2", line)


def _short(title: str | None) -> str | None:
    """USAspending gives a full description, with HTML codes, in place of a title."""
    return title and textwrap.shorten(html.unescape(title), 300, placeholder=" [shortened]")


def _stamp(moment: datetime) -> str:
    return moment.strftime("%Y-%m-%d %H:%M UTC")


def find_gaps(references: Sequence[GrantReference], screening: Screening) -> list[str]:
    """Lookups and screening that failed, as plain text. These make an audit incomplete."""
    gaps = [
        f"Award {r.printed}: {r.status_reason}"
        for r in references
        if r.status is AwardStatus.COULD_NOT_CHECK
    ]
    if not screening.complete:
        gaps.append(f"QRP screening: {screening.not_assessed_reason}")
    return gaps


def _worst_severities(screening: Screening) -> dict[Practice, Severity]:
    """The worst severity for each flagged practice, so repeated quotes count once."""
    order = list(Severity)  # worst first
    return {
        r.practice: min((i.severity for i in r.indicators), key=order.index)
        for r in screening.results
        if r.indicators
    }


def bs_score(screening: Screening) -> str:
    """Rate the paper "high", "medium", "low" or "not rated"."""
    worst = list(_worst_severities(screening).values())
    if Severity.HIGH in worst or worst.count(Severity.MEDIUM) >= 3:
        return "high"
    if sum(r.outcome in _CHECKED for r in screening.results) < _MIN_CHECKED:
        return "not rated"
    return "medium" if worst.count(Severity.MEDIUM) == 2 else "low"


def review_notes(
    paper: Paper, references: Sequence[GrantReference], screening: Screening
) -> str:
    """A short list of what a person should look at, for the run summary."""
    notes = ["RETRACTED"] if paper.retracted else []
    notes += paper.notices
    notes.append(f"BS score: {bs_score(screening)}")
    severities = [i.severity for r in screening.results for i in r.indicators]
    if severities:
        parts = [f"{severities.count(s)} {s}" for s in Severity if s in severities]
        notes.append(f"{_count(len(severities), 'QRP indicator')} ({', '.join(parts)})")
    ambiguous = sum(r.status is AwardStatus.AMBIGUOUS for r in references)
    if ambiguous:
        notes.append(_count(ambiguous, "ambiguous award"))
    return "; ".join(notes)


def _count(number: int, thing: str) -> str:
    return f"{number} {thing}" + ("" if number == 1 else "s")


def render_audit(
    paper: Paper,
    references: Sequence[GrantReference],
    screening: Screening,
    audited_at: datetime,
    run_id: str | None = None,
) -> str:
    sections = [
        f"# Paper Audit: {_safe(paper.title)}",
        "> Automated screening for human review. Indicators are not findings of misconduct.",
        *_score_section(screening),
        *_paper_section(paper, audited_at),
        *_awards_section(references),
        *_evidence_section(screening),
        *_gaps_section(references, screening),
        *_method_section(screening),
    ]
    outcome = ItemOutcome.AUDITED
    if find_gaps(references, screening):
        outcome = ItemOutcome.AUDITED_WITH_GAPS
    # Last, so that a file cut short is not mistaken for a complete one. See read_result.
    sections.append(_bullets([("Result", outcome), ("Run", run_id or "None")]))
    return "\n\n".join(sections) + "\n"


def read_result(path: Path, run_id: str) -> RunItem | None:
    """Rebuild the outcome of a paper from its audit file, if the file belongs to the run."""
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None
    ending = re.search(r"^- \*\*Result\*\*: (.+)\n- \*\*Run\*\*: (\S+)\n\Z", text, re.MULTILINE)
    title = re.search(r"^- \*\*Title\*\*: (.+)$", text, re.MULTILINE)
    pmcid = re.search(r"^- \*\*PMCID\*\*: (PMC\d+) ", text, re.MULTILINE)
    if not (ending and title and pmcid and ending[2] == run_id):
        return None
    outcome = ItemOutcome(ending[1])
    # The details were lost with the interruption, but the file has them.
    note = "Recovered after an interruption. See the audit file"
    return RunItem(
        pmcid[1],
        title=re.sub(r"\\(.)", r"\1", title[1]),
        outcome=outcome,
        reason=note if outcome is ItemOutcome.AUDITED_WITH_GAPS else None,
        audit_file=path.name,
        review=note,
    )


def _bullets(pairs) -> str:
    return "\n".join(f"- **{name}**: {value}" for name, value in pairs)


def _table(header: Sequence[str], rows: Sequence[Sequence[str]]) -> str:
    lines = [header, ["---"] * len(header), *rows]
    return "\n".join("| " + " | ".join(line) + " |" for line in lines)


def _score_section(screening: Screening):
    score = bs_score(screening)
    yield "## BS Score"
    yield f"**{score.capitalize()}**"
    if not screening.complete:
        yield "We could not check this paper, so it has no score. This is neither good nor bad."
        return
    yield _SCORE_MEANINGS[score]
    worst = _worst_severities(screening)
    if worst:
        labels = {Severity.HIGH: "Serious", Severity.MEDIUM: "Moderate", Severity.LOW: "Minor"}
        yield "Possible signs of:"
        yield _bullets(
            (labels[s], _PLAIN_NAMES[p]) for s in Severity for p in worst if worst[p] is s
        )
    checked = sum(r.outcome in _CHECKED for r in screening.results)
    yield (
        f"We look for {len(Practice)} research habits that can make results look stronger than they"
        f" are. This paper gave enough information to check {checked} of them. An AI model does the"
        " checking and can be wrong. A warning sign can have an innocent explanation, and the score"
        " does not mean that anyone was dishonest."
    )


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
            ("Found through", _safe(", ".join(paper.source_names))),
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
                    ("Award title", _safe(_short(award.title))),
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
        f"Screening for {r.practice}: {r.explanation}"
        for r in screening.results
        if r.outcome is PracticeOutcome.COULD_NOT_ASSESS
    ]
    yield "\n".join(f"- {_safe(gap)}" for gap in gaps) or "None"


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
    run_id: str | None = None,
) -> Path:
    """Write a new file. An existing file is never opened for writing."""
    text = render_audit(paper, references, screening, audited_at, run_id)
    folder.mkdir(parents=True, exist_ok=True)
    stem = f"{audited_at.strftime('%Y%m%dT%H%M%SZ')}-{paper.pmcid}"
    attempt = 1
    while True:
        path = folder / (f"{stem}.md" if attempt == 1 else f"{stem}-{attempt}.md")
        try:
            file = path.open("xb")
        except FileExistsError:
            attempt += 1
            continue
        try:
            with file:
                file.write(text.encode("utf-8"))
        except BaseException:
            path.unlink()  # this call created it, and it is incomplete
            raise
        return path


# --- Run summary ----------------------------------------------------------------


def render_summary(run: Run) -> str:
    criteria = run.criteria
    if criteria.single_paper:
        asked = [("Paper requested", _safe(criteria.query))]
    else:
        asked = [
            ("Query", _safe(criteria.query)),
            ("Sources", ", ".join(criteria.sources)),
            ("Published from", criteria.date_from or "any date"),
            ("Published to", criteria.date_to or "any date"),
            ("Limit", criteria.limit),
            ("Order", "most relevant first, as ranked by each source, taking sources in turn"),
        ]
    finished = _stamp(run.finished_at) if run.finished_at else "not finished"
    outcomes = [item.outcome for item in run.items]
    counts = [[str(o), str(outcomes.count(o))] for o in ItemOutcome]
    rows = [
        [
            _safe(item.identifier),
            _safe(item.title),
            _safe(", ".join(item.source_names)),
            str(item.outcome),
            _safe(item.reason or "None"),
            _safe(item.review or "None"),
            f"[{item.audit_file}]({item.audit_file})" if item.audit_file else "None",
        ]
        for item in run.items
    ]
    header = ["Paper", "Title", "Found through", "Outcome", "Reason", "For review", "Audit file"]
    sections = [f"# Run Summary: {run.run_id}"]
    if not run.finished_at:
        waiting = f"{len(run.pending())} of {len(run.items)}"
        sections.append(
            f"> **INCOMPLETE**: {waiting} papers were not processed when this was written. If the run"
            f" has stopped, continue it with `uv run grantworkflow resume {run.run_id}`."
        )
    sections += [
        "> Automated screening for human review. Indicators are not findings of misconduct.",
        "## Search Criteria",
        _bullets([*asked, ("Started", _stamp(run.started_at)), ("Finished", finished)]),
        "## Outcomes",
        _table(["Outcome", "Papers"], [*counts, ["Total", str(len(run.items))]]),
        "## Papers",
        _table(header, rows) if rows else "No papers matched.",
        "## Source Problems",
        "\n".join(f"- {_safe(p)}" for p in run.problems) or "None",
        "## Notes",
        "\n".join(f"- {_safe(n)}" for n in run.notes) or "None",
    ]
    return "\n\n".join(sections) + "\n"


def write_summary(folder: Path, run: Run) -> Path:
    """Write or update the summary. Its name belongs to this run alone."""
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"run-{run.run_id}.md"
    # Written aside and moved, so an interruption cannot leave half a file.
    temporary = path.with_suffix(".partial")
    temporary.write_bytes(render_summary(run).encode("utf-8"))
    os.replace(temporary, path)
    return path
