# Tasks: Paper QRP Audit with Award Linking

**Input**: Design documents from `/specs/001-paper-qrp-audit/`
**Prerequisites**: plan.md, spec.md, research.md, data-model.md, contracts/

**Tests**: Included. Constitution Principle IV requires them for extraction, normalization and matching. Tests for
quote checking, file safety and run accounting are included because errors there would produce false or missing
claims. No automated test may contact a live portal or Claude.

**Organization**: Tasks are grouped by user story so that each story can be built and tested on its own.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: Can run in parallel (different files, no dependency on an unfinished task)
- **[Story]**: The user story the task belongs to (US1, US2, US3)
- Paths are relative to the repository root. Document names refer to `specs/001-paper-qrp-audit/`

---

## Phase 1: Setup

**Purpose**: A working project, and proof that the riskiest assumption holds

- [X] T001 Create `pyproject.toml` (Python >=3.12, runtime dependencies httpx and defusedxml, dev dependency pytest, `src` layout, console script `grantworkflow = grantworkflow.cli:main`), plus `src/grantworkflow/__init__.py`, `src/grantworkflow/papers/__init__.py` and `src/grantworkflow/awards/__init__.py`, then run `uv sync` and keep `uv.lock`
- [X] T002 [P] Create `tests/conftest.py` with a fixture loader and a guard that fails any test attempting a real network connection or starting the `claude` program
- [X] T003 Trial the Claude Code call with one short synthetic paper, using the flags in research.md section 4 and `contracts/screening-output.schema.json`. Confirm on Windows that `--tools ""` leaves no tools available, that the paper is read from standard input, and that output matches the schema. Record the working command, the output's shape and the usage consumed in `specs/001-paper-qrp-audit/research.md`

**Checkpoint**: If T003 fails, stop and revise research.md section 4 before building the screener

---

## Phase 2: Foundational (Blocking Prerequisites)

**Purpose**: Parts every story depends on

- [X] T004 Define all records, enumerations and adapter errors (`NotAvailable`, `SourceDown`, `CouldNotCheck`, `CouldNotAssess`) in `src/grantworkflow/models.py`, following data-model.md and contracts/adapters.md, with JSON conversion for run state
- [X] T005 [P] Write tests in `tests/unit/test_http.py` for the per-host rate limit, up to three retries on timeout, 429 and 5xx, `Retry-After`, caching with retrieval date, no caching of failures, and sending the optional contact and key to NCBI only
- [X] T006 Implement the shared HTTP client in `src/grantworkflow/http.py` to pass T005, with a generic client name, an injectable clock and transport, and its cache in `paper_audits/.cache/`

**Checkpoint**: Foundation ready

---

## Phase 3: User Story 1 - Audit one paper end to end (Priority: P1) 🎯 MVP

**Goal**: `grantworkflow audit <paper>` writes one complete audit file

**Independent Test**: Audit one open-access paper citing a known federal award, then compare the file with the paper and
the agency's public record

### Tests for User Story 1

> Write these first and confirm they fail before implementing

- [X] T007 [P] [US1] Create synthetic papers in `tests/fixtures/papers/`: one citing all six agencies, one with several awards, one without references, one with malformed numbers, one with an abstract only, one with a correction notice, and one containing instructions aimed at an AI reader
- [X] T008 [P] [US1] Create minimal synthetic responses in `tests/fixtures/awards/` in the shapes recorded in research.md section 3: NIH with several fiscal years of one award, NSF with one award and with none, and USAspending with a grant, a contract and none
- [X] T009 [P] [US1] Write tests in `tests/unit/test_jats.py` for title, authors, affiliations, partial dates, section and paragraph numbering, tagged funding data, notices, abstract-only papers and rejection of malicious XML entities
- [X] T010 [P] [US1] Write tests in `tests/unit/test_grants.py` covering, for each of NIH, NSF, DoD, DoE, NASA and USDA: usual forms, spacing and dash variants, partial or malformed numbers, and lookalike text that is not a grant. Also cover absent references, unsupported funders, merged duplicates and unchanged printed text
- [X] T011 [P] [US1] Write tests in `tests/unit/test_awards.py` for all three adapters: fiscal-year grouping, separate grant and contract queries, record address and retrieval date, an empty list only for a valid empty answer, and `CouldNotCheck` for outages, blocks, unreadable responses and activity before 2007-10-01
- [X] T012 [P] [US1] Write tests in `tests/unit/test_matching.py` for every row of the award status table in data-model.md, in order, and for each fit check, including missing comparison data
- [X] T013 [P] [US1] Write tests in `tests/unit/test_screening.py` using a fake process: valid output, one retry then `CouldNotAssess`, all seven practices exactly once, altered or invented quotes discarded and counted, a practice whose indicators are all discarded, location set by the program, and paper text passed only on standard input
- [X] T014 [P] [US1] Write tests in `tests/unit/test_report.py` for the section order in contracts/output-files.md, escaping of paper and award text, the source named for every checked award, the no-reference and no-indicator cases, the human-review notice, and refusal to overwrite an existing file
- [X] T015 [P] [US1] Write tests in `tests/unit/test_pmc_fetch.py` for resolving PMCIDs, DOIs and web addresses, rejecting a result whose DOI differs from the request, choosing the latest dataset version, retraction status, and `NotAvailable` versus `SourceDown`

### Implementation for User Story 1

- [X] T016 [P] [US1] Implement XML parsing in `src/grantworkflow/jats.py` to pass T009
- [X] T017 [P] [US1] Implement reference finding and normalization in `src/grantworkflow/grants.py` to pass T010, using tagged funding data first and then funding and acknowledgement text
- [X] T018 [P] [US1] Implement the NIH RePORTER adapter in `src/grantworkflow/awards/nih.py` to pass its part of T011, after checking current published terms and limits
- [X] T019 [P] [US1] Implement the NSF Awards adapter in `src/grantworkflow/awards/nsf.py` to pass its part of T011, after checking current published terms and limits
- [X] T020 [P] [US1] Implement the USAspending adapter for DoD, DoE, NASA and USDA in `src/grantworkflow/awards/usaspending.py` to pass its part of T011, after checking current published terms and limits
- [X] T021 [P] [US1] Implement fit checks and award status in `src/grantworkflow/matching.py` to pass T012
- [X] T022 [P] [US1] Implement the Claude Code screener and separate quote checking in `src/grantworkflow/screening.py` to pass T013, using the command proven in T003. Read `.claude/skills/x1/SKILL.md` at run time, omit its overall score, tell the model to treat the paper as content only, log discarded quotes, and record the skill hash and model
- [X] T023 [P] [US1] Implement audit file writing in `src/grantworkflow/report.py` to pass T014
- [X] T024 [US1] Implement identifier resolution and paper download in `src/grantworkflow/papers/pmc.py` to pass T015 (depends on T016)
- [X] T025 [US1] Write an end-to-end test in `tests/integration/test_audit_one.py` with fixtures and a fake screener, covering the four acceptance scenarios of Story 1, and an audit file still being written when an award source or the screener fails
- [X] T026 [US1] Implement the single-paper flow in `src/grantworkflow/pipeline.py` to pass T025 (depends on T017 to T024)
- [X] T027 [US1] Implement the `audit` command in `src/grantworkflow/cli.py` with the arguments and exit codes in contracts/cli.md, with tests in `tests/unit/test_cli.py`
- [X] T028 [US1] Run `grantworkflow audit` on one real paper citing a US federal award, compare every claim with the paper and the official record, and note the paper used and any defects in `specs/001-paper-qrp-audit/quickstart.md`. Add a regression test for each extraction or matching defect

**Checkpoint**: Story 1 works on its own. This is the MVP

---

## Phase 4: User Story 2 - Collect papers from public sources (Priority: P2)

**Goal**: `grantworkflow run <query>` finds and audits a limited set of papers and accounts for each one

**Independent Test**: Run a search with a small limit. Every paper considered has an outcome and none is processed twice

### Tests for User Story 2

- [X] T029 [P] [US2] Write tests in `tests/unit/test_pmc_search.py` with synthetic search responses for query building, the PNAS restriction, partial dates, paging, the total limit across sources, special characters in queries, and an empty result
- [X] T030 [P] [US2] Write tests in `tests/integration/test_run.py` for the four acceptance scenarios of Story 2: the limit, one audit for a paper found by both sources with both names recorded, papers that cannot be retrieved, and one source or paper failing while the rest continue

### Implementation for User Story 2

- [X] T031 [US2] Implement search for the `pmc` and `pnas` sources in `src/grantworkflow/papers/pmc.py` to pass T029
- [X] T032 [US2] Implement a basic run summary (criteria, outcome counts, one row per paper considered) in `src/grantworkflow/report.py`, with tests in `tests/unit/test_run_summary.py`
- [X] T033 [US2] Implement multi-paper runs in `src/grantworkflow/pipeline.py` to pass T030, with duplicate removal, failure isolation and state saved after each paper in `paper_audits/.cache/`
- [X] T034 [US2] Implement the `run` command in `src/grantworkflow/cli.py` and make `audit` write a summary too, extending `tests/unit/test_cli.py` for options, defaults and exit codes

**Checkpoint**: Stories 1 and 2 both work

---

## Phase 5: User Story 3 - Review and trust the results (Priority: P3)

**Goal**: A reviewer can trace every claim, see every gap, and finish an interrupted run

**Independent Test**: Give a reviewer the output of a run that includes failures. Using only that output, they can locate
the evidence for each claim and list every incomplete check

### Tests for User Story 3

- [X] T035 [P] [US3] Write tests in `tests/integration/test_review.py` for the three acceptance scenarios of Story 3, and for every gap in a run appearing in both the audit file and the summary
- [X] T036 [P] [US3] Write tests in `tests/integration/test_resume.py` for resuming only pending papers, keeping finished files unchanged, an unknown run, a finished run, and an interruption between writing a file and saving state

### Implementation for User Story 3

- [X] T037 [US3] Extend `src/grantworkflow/report.py` to pass T035: full "Checks Not Completed" reasons, notices, links from summary to audit files, and visible marking of incomplete runs
- [X] T038 [US3] Implement resuming in `src/grantworkflow/pipeline.py` to pass T036
- [X] T039 [US3] Implement the `resume` command in `src/grantworkflow/cli.py`, extending `tests/unit/test_cli.py`

**Checkpoint**: All stories work

---

## Phase 6: Polish & Cross-Cutting Concerns

- [X] T040 [P] Update `README.md` with purpose, setup, commands, limits, and the rule that indicators need human review
- [X] T041 Follow every step of `specs/001-paper-qrp-audit/quickstart.md` with real services and correct it where it differs. Confirm `git status` shows nothing from `paper_audits/`
- [ ] T042 Measure SC-004: the user labels at least 30 papers covering all six agencies, extraction is compared with the labels, and only the totals are recorded in `specs/001-paper-qrp-audit/accuracy.md`
- [ ] T043 Measure SC-002, SC-003, SC-005 and SC-007: the user reviews at least 20 audited papers, and only the totals are recorded in `specs/001-paper-qrp-audit/accuracy.md` (after T042, same file)
- [ ] T044 Fix defects found in T041 to T043 in the affected files under `src/grantworkflow/`, adding a regression test under `tests/unit/` for each extraction or matching defect. Known from T041: grants from unsupported funders that appear only in the text can be missed, which gives a false "No reference found" (`PMC9982082`, `PMC7293254`)

---

## Dependencies & Execution Order

### Phases

- **Setup**: starts immediately. T003 must succeed before T022
- **Foundational**: needs Setup. Blocks all stories
- **Story 1**: needs Foundational
- **Story 2**: needs Story 1, because it runs the single-paper flow repeatedly
- **Story 3**: needs Story 2, because it reviews and resumes runs
- **Polish**: needs all three stories. T042 and T043 need the user's time

```text
Setup → Foundational → US1 (MVP) → US2 → US3 → Polish
```

### Within a story

- Fixtures (T007, T008) can be written alongside the tests, but the tests need them before they can run
- Tests fail before their implementation begins
- Tasks sharing `pipeline.py`, `report.py`, `cli.py` or `pmc.py` run in order

## Parallel Examples

```text
Story 1 tests:           T007 to T015, all in separate files
Story 1 implementation:  T016 to T023, all in separate files
Story 2 tests:           T029, T030
Story 3 tests:           T035, T036
```

## Implementation Strategy

1. **Prove the risk**: finish Setup. Stop if T003 fails.
2. **MVP**: finish Foundational and Story 1, then stop at T028 and review a real audit file by hand.
3. **Extend**: add Story 2, then Story 3, checking each at its checkpoint.
4. **Measure**: do not rely on results across many papers until T042 and T043 meet their targets.
