# Contract: Output Files

All output is under `paper_audits/`, which git ignores.

| Path | Content |
|------|---------|
| `<UTC time>-<PMCID>.md` | One audit. `-2`, `-3` and so on is added if the name is taken |
| `run-<run_id>.md` | One run summary |
| `.cache/` | Downloaded papers, saved responses and run state |

Audit files are created only if the name is free. An existing file is never opened for writing.

## Audit file

Sections appear in this order and are never omitted.

```markdown
# Paper Audit: <title>

> Automated screening for human review. Indicators are not findings of misconduct.

## Paper
Authors, PMCID, DOI, publication date, source address, searches that found it, licence, notices, audit date

## Awards
| Award reference (as printed) | Agency | Status | Official record | Retrieved |

### <award reference>
Location in paper, normalized number, record source, award title, recipient, dates, status reason

## QRP Evidence
| Practice | Result |

### <practice>: <severity>
> <verbatim quote>

Location, reasoning

## Checks Not Completed
Each check that could not be done, with its reason, or "None"

## Method
Skill hash, model, screening time, number of discarded quotes, result, run ID
```

- With no references, the Awards section reads "No reference found".
- With no indicators, the table still lists all seven practices.
- Text taken from papers or award records is escaped so that it cannot alter the file's structure.

## Run summary

Search criteria, start and finish times, counts by outcome, then one row per paper considered: identifier,
title, sources, outcome, reason, points for human review and a link to its audit file. Sources that failed and search notes, such as how
many papers matched, follow.

The summary is written when the run starts and updated after each paper. Until the run finishes, it is marked
"INCOMPLETE" and gives the command to continue. Points for review are the number of QRP indicators by severity,
ambiguous awards, and correction or retraction notices.

The result and run ID are the last lines of an audit file. After an interruption they show that a file is
complete and belongs to the run, so the paper is not audited twice.
