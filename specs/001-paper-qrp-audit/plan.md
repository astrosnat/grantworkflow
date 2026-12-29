# Implementation Plan: Paper QRP Audit with Award Linking

**Branch**: `001-paper-qrp-audit` | **Date**: 2026-12-29 | **Spec**: [spec.md](spec.md)
**Input**: Feature specification from `/specs/001-paper-qrp-audit/spec.md`

## Summary

A command-line tool collects open-access papers from PMC (including PNAS), extracts their grant references,
checks those against federal award records, screens each paper for QRP indicators using the installed `x1`
skill, and writes one Markdown audit file per paper to `paper_audits/`. Ordinary code handles retrieval,
award matching, quote checking and file writing. Claude is used only for the screening judgment, without
access to tools.

## Technical Context

**Language/Version**: Python 3.12+  
**Primary Dependencies**: httpx, defusedxml, Claude Code CLI (external program)  
**Storage**: Files under paper_audits/ (Markdown output, JSON cache and run state)  
**Testing**: pytest with saved or synthetic responses  
**Target Platform**: Windows 11, run locally; no Windows-only code intended
**Project Type**: cli  
**Performance Goals**: A 10-paper run completes unattended; no speed target, since screening time is unmeasured  
**Constraints**: At most 1 request per second per host; no live portals in tests; no papers or credentials in git  
**Scale/Scope**: One user, about 10 papers per run, 2 paper sources, 6 agencies through 3 award sources

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

Source: `.specify/memory/constitution.md`. Checked against version 1.1.0. Result after design: all gates PASS.

- [x] **I. Verifiable Evidence**: PASS. References keep printed text and location; awards keep record address and date; quotes are checked by code
- [x] **II. Authoritative Source Verification**: PASS. NIH and NSF use agency records; the other four use USAspending.gov, which Principle II accepts. The source is always named
- [x] **III. Explicit Uncertainty**: PASS. Failed lookups raise an error distinct from an empty result; every paper considered is in the summary
- [x] **IV. Tested Extraction and Matching**: PASS. Tests are planned for all six agency formats, malformed and absent references, using saved responses
- [x] **V. Modular, Simple Pipeline**: PASS. Stages are separate modules, portals sit behind adapters, two runtime libraries
- [x] **Data and Access Constraints**: PASS. Designated services only; output and cache are git-ignored; fixtures are synthetic or redistributable

## Project Structure

### Documentation (this feature)

```text
specs/001-paper-qrp-audit/
├── plan.md
├── research.md
├── data-model.md
├── quickstart.md
├── contracts/
│   ├── cli.md
│   ├── output-files.md
│   ├── adapters.md
│   └── screening-output.schema.json
└── tasks.md             # Created later by /speckit.tasks
```

### Source Code (repository root)

```text
pyproject.toml
src/grantworkflow/
├── cli.py               # Commands and exit codes
├── pipeline.py          # Order of stages, run state, resume
├── models.py            # Records from data-model.md
├── http.py              # Rate limit, retries, cache
├── jats.py              # XML to Paper
├── grants.py            # Find and normalize grant references
├── matching.py          # Fit checks and award status
├── screening.py         # Claude Code call and quote checking
├── report.py            # Audit files and run summary
├── papers/
│   └── pmc.py           # pmc and pnas sources
└── awards/
    ├── base.py          # What every award source shares
    ├── nih.py
    ├── nsf.py
    └── usaspending.py   # DoD, DoE, NASA, USDA

tests/
├── fixtures/
├── unit/
└── integration/         # Whole pipeline with saved responses and a fake screener
```

**Structure Decision**: One Python package. No `lib/` directory is used because `.gitignore` excludes that name.

## Delivery Order

1. **Trial**: one paper through the Claude Code call, to prove the flags in research section 4.
2. **Story 1 (P1)**: `audit` for one paper, all six agencies, audit file.
3. **Story 2 (P2)**: `run` with search, limits, duplicates and failure isolation.
4. **Story 3 (P3)**: run summary, `resume`, and the notices and gaps sections.
5. **Accuracy check**: the hand-labelled samples in SC-004 and SC-007. These need the user's time to label.

## Risks

| Risk | Response |
|------|----------|
| Screening flags sound papers | Quotes are checked, wording stays neutral, SC-007 measures reviewer agreement |
| A real quote is misinterpreted | Code cannot detect this. Human review is required before relying on a result |
| Few papers cite a given agency | The SC-004 sample is chosen by agency, not at random |
| A paper contains instructions for the AI | No tools, fixed output schema, quote checking |

## Complexity Tracking

No violations to justify.
