# Feature Specification: Paper QRP Audit with Award Linking

**Feature Branch**: `001-paper-qrp-audit`  
**Created**: 2026-12-29  
**Status**: Draft  
**Input**: User description: "user flow should go like this: crawl publicly available sites like nih, pnas etc. for papers; check for evidence of questionable research practices using installed claude skill; backreference specific grant and agency with award; put in a new file in /paper_audits/ with award reference, award agency, evidence of QRPs"

**Terms**: A *questionable research practice* (QRP) is conduct such as p-hacking, HARKing or selective reporting. A *QRP indicator* is a passage or pattern in a paper that may point to one. An indicator is not a finding of misconduct.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Audit one paper end to end (Priority: P1)

A researcher points the workflow at one publicly available paper. The workflow retrieves it, screens it for QRP indicators, finds the grant it cites, confirms the award with the funding agency, and writes an audit file containing the award reference, the award agency and the evidence.

**Why this priority**: This is the complete flow at its smallest size. It is useful without any crawling and proves that each step feeds the next.

**Independent Test**: Supply one open-access paper that cites a known federal award. Check the audit file against the paper and the agency's public record.

**Acceptance Scenarios**:

1. **Given** a public paper citing a valid award from an in-scope agency, **When** the audit runs, **Then** a new file in `paper_audits/` contains the award reference, the award agency, the matching official record and the QRP screening result.
2. **Given** a paper with a QRP indicator, **When** the audit runs, **Then** the file gives the practice type, a verbatim passage, its location, and why it was flagged.
3. **Given** a paper with no QRP indicators, **When** the audit runs, **Then** a file is still written and states that none were identified.
4. **Given** a paper citing several awards, **When** the audit runs, **Then** each award is listed with its own agency and verification status.

---

### User Story 2 - Collect papers from public sources (Priority: P2)

A researcher gives search criteria, such as topic, date range, source and a maximum number of papers. The workflow collects matching papers from supported public sources and audits each one.

**Why this priority**: Collection turns a single-paper tool into a survey tool, but depends on Story 1 for its value.

**Independent Test**: Run a search limited to a small number of papers. Confirm that every matching paper collected is accounted for in the run summary and none is processed twice.

**Acceptance Scenarios**:

1. **Given** search criteria and a limit of 10, **When** a run completes, **Then** no more than 10 papers are audited and each has a recorded outcome.
2. **Given** the same paper is available from two sources, **When** a run completes, **Then** it is audited once and both source locations are recorded.
3. **Given** a paper is behind a paywall or its source disallows automated access, **When** the workflow reaches it, **Then** it is not retrieved and the reason is recorded.
4. **Given** one source is unavailable, **When** a run is in progress, **Then** papers from other sources are still processed.

---

### User Story 3 - Review and trust the results (Priority: P3)

A researcher reviews a run. They can see what was checked, what could not be checked, and which results need human judgment, and they can trace each claim to its origin.

**Why this priority**: Audit files name real papers and awards. Reviewers need to judge the evidence themselves before relying on it.

**Independent Test**: Give a reviewer the output of a run that includes failures. They should be able to locate the evidence for every claim and list all incomplete checks using only the output.

**Acceptance Scenarios**:

1. **Given** an agency portal is down, **When** an award is looked up, **Then** its status is "could not be checked", not "not found".
2. **Given** a completed run, **When** the reviewer opens the run summary, **Then** they see the search criteria and the outcome of every paper considered.
3. **Given** a paper was audited before, **When** it is audited again, **Then** a new file is created and the earlier one is unchanged.

### Edge Cases

- **No grant reference**: the audit file is written with award status "no reference found".
- **Funder outside the supported agencies**: the reference and funder are recorded as printed, marked "agency not supported".
- **Malformed or partial award number**: the text is kept as printed. Multiple plausible matches are marked "ambiguous" and all are listed.
- **Award record does not fit the paper** (for example, different investigators or dates that do not overlap): the award is marked "ambiguous" and the mismatch is described.
- **Unreadable paper, or only an abstract is available**: QRP screening is marked "could not be assessed".
- **Practice not detectable from the paper alone** (for example, outcome switching with no registered protocol): that practice is marked "could not be assessed", not "none identified".
- **Retracted or corrected paper**: a notice shown by the source is recorded in the audit file.
- **Paper text containing instructions aimed at an AI reader**: the text is treated only as content to analyze and does not change the workflow's behavior.
- **Interrupted run**: finished audit files are kept, and the remaining papers can be processed without repeating them.

## Requirements *(mandatory)*

### Functional Requirements

**Collecting papers**

- **FR-001**: Users MUST be able to audit a single paper by giving its identifier or public address.
- **FR-002**: Users MUST be able to start a run by giving a topic or keywords, with optional date range and source, and a maximum number of papers.
- **FR-003**: System MUST collect papers from at least two public sources, covering NIH-hosted papers and PNAS papers.
- **FR-004**: System MUST retrieve only publicly available papers, MUST follow each source's access terms and rate limits, and MUST NOT bypass paywalls or access controls.
- **FR-005**: System MUST detect duplicate papers within a run and audit each paper once.

**Screening for QRPs**

- **FR-006**: System MUST screen each readable paper using the project's installed research-integrity skill.
- **FR-007**: Screening MUST report a result for each of p-hacking, HARKing, selective reporting, optional stopping, outcome switching, suspicious rounding and cherry-picking: "indicator found", "none identified", "could not be assessed" or "not applicable".
- **FR-008**: Every reported indicator MUST include the practice type, a verbatim passage, its location in the paper, the reasoning and a severity.
- **FR-009**: System MUST confirm that each quoted passage appears in the source paper, and MUST exclude and log any indicator whose passage does not.
- **FR-010**: Output MUST describe results as indicators for human review and MUST NOT state that misconduct occurred.

**Linking awards**

- **FR-011**: System MUST extract every grant reference in the paper, keeping the text as printed and its location.
- **FR-012**: System MUST identify the awarding agency for each reference, supporting USDA, DoD, DoE, NIH, NASA and NSF.
- **FR-013**: System MUST check each supported reference against the agency's official public award record and store the record's identifier or address and the retrieval date.
- **FR-014**: Each reference MUST have exactly one status: "verified", "ambiguous", "not found", "could not be checked" or "agency not supported". A paper without references MUST be marked "no reference found".
- **FR-015**: When a secondary source is used because an official one is unavailable, the output MUST name it and MUST NOT mark the award "verified".

**Writing audit files**

- **FR-016**: System MUST write one new file per audited paper in `paper_audits/`, readable without special tools.
- **FR-017**: Each audit file MUST contain the paper's title, authors, identifier and source address; each award reference, agency and status; the QRP results with evidence; and the audit date.
- **FR-018**: System MUST NOT overwrite an existing audit file.
- **FR-019**: System MUST write a summary for each run listing the search criteria and the outcome of every paper considered, including those skipped or failed.
- **FR-020**: A failure on one paper, source or agency MUST NOT stop the remaining papers from being processed.
- **FR-021**: Audit files and retrieved papers MUST stay out of version control and MUST NOT be published by the workflow.

### Key Entities

- **Paper**: a publication under audit, with title, authors, identifier, source locations, publication date and text availability.
- **Grant Reference**: a funding statement as printed in a paper, with its location and normalized award number. A paper has zero or more.
- **Award**: an agency's official record, with award number, agency, title, recipient, dates and record address. A reference may match zero, one or several.
- **QRP Indicator**: a possible questionable practice in a paper, with type, passage, location, reasoning and severity.
- **Audit File**: the record for one paper from one audit, combining its grant references, awards and QRP results.
- **Run**: one execution over a set of papers, with its criteria, dates and per-paper outcomes.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: 100% of papers considered in a run appear in its summary with an outcome.
- **SC-002**: 100% of quoted passages in audit files can be found verbatim in the source paper.
- **SC-003**: 100% of awards marked "verified" match an official agency record when checked by hand.
- **SC-004**: On a hand-labelled set of at least 30 papers covering all six agencies, at least 90% of printed grant references are extracted with the correct agency.
- **SC-005**: A reviewer can trace any award or QRP claim to its source in under 2 minutes using only the audit file and its links.
- **SC-006**: A user can start a run of 10 papers with one request and receive all results without further input.
- **SC-007**: On a hand-reviewed sample of at least 20 audited papers, a reviewer agrees that at least 80% of reported indicators merit a closer look.

## Assumptions

- The user is a researcher working alone on their own computer. Accounts and shared access are out of scope.
- "Crawl" means targeted collection from user-supplied criteria, not copying whole sites. A run defaults to at most 10 papers when no limit is given.
- "New file" means one file per paper, plus one summary per run.
- "Installed claude skill" means the project's `x1` (Research Guardian) skill. Only its QRP screening is needed. Its overall integrity score is left out because a single number is not traceable to evidence.
- All audited papers get a file, including those with no indicators or no award, so that results are not skewed toward flagged papers.
- "NIH" as a paper source means NIH-hosted public papers. This is separate from NIH as an awarding agency.
- PNAS papers may be obtained through another permitted public host if PNAS does not allow automated access.
- Sources beyond NIH and PNAS can be added later and are out of scope for the first version.
- Papers are in English and screening uses the main text. Supplementary files and raw data re-analysis are out of scope.
- Contacting authors, institutions or agencies, and publishing results, are out of scope.

### Dependencies

- Public availability of paper sources and of the six agencies' award records.
- Some agency portals may require a US network location, and the DoD source listed in the planning notes is recorded as down. Until a DoD source is chosen, DoD awards may be marked "could not be checked".
