<!--
Sync Impact Report
- Version change: 1.0.0 → 1.1.0 (MINOR: Principle II now defines which records count as official)
- Reason: maintainer decided on 2026-12-29 that USAspending.gov records can support "verified"
- Modified principles: II. Authoritative Source Verification (title unchanged)
- Principles in force:
  - I. Verifiable Evidence (NON-NEGOTIABLE)
  - II. Authoritative Source Verification
  - III. Explicit Uncertainty
  - IV. Tested Extraction and Matching
  - V. Modular, Simple Pipeline
- Added sections: none
- Removed sections: none
- Templates:
  - ✅ .specify/templates/plan-template.md (reviewed for 1.1.0, no change needed)
  - ✅ .specify/templates/tasks-template.md (reviewed for 1.1.0, no change needed)
  - ✅ .specify/templates/spec-template.md (reviewed, no change needed)
  - ✅ README.md (reviewed, no change needed)
  - ⚠ .claude/skills/speckit-tasks/SKILL.md line 134 still says all tests are optional, which
    conflicts with Principle IV (pending)
  - n/a .specify/templates/commands/ (directory does not exist)
- Follow-up TODOs:
  - Other than the USAspending.gov decision, principles were inferred from README.md and
    planning_documents/find_grant_refs.md; maintainer confirmation is pending.
-->

# Grantworkflow Constitution

## Core Principles

### I. Verifiable Evidence (NON-NEGOTIABLE)

- Every reported link between a paper and a grant MUST record the source document, the page or
  text location, the verbatim grant reference as printed, and the normalized identifier.
- Every link reported as verified MUST also record the portal consulted, the matching record's
  URL or identifier, and the retrieval date.
- Grant numbers, award details and matches MUST NOT be invented or filled in by inference.

Rationale: the output makes factual claims about research funding. A claim nobody can trace
back to its source cannot be checked or corrected.

### II. Authoritative Source Verification

- A reference found in a paper is a candidate until it is checked against an official record from
  the funding agency.
- An official record is one published by the funding agency, or one the agency submitted to
  USAspending.gov. Either can support a "verified" result.
- Every result MUST name the source it was checked against.
- Agencies in scope are USDA, DoD, DoE, NIH, NASA and NSF. Adding or removing an agency MUST be
  recorded as an amendment to this constitution.
- A secondary source MAY be used when an official portal is unavailable, but the result MUST name
  that source and MUST NOT be labelled as officially verified.

Rationale: papers contain typos, partial numbers and ambiguous acknowledgements. Only the
agency record settles whether an award exists.

### III. Explicit Uncertainty

- Every candidate MUST end in a distinct recorded status that separates at least: verified,
  ambiguous, not found, and could not be checked.
- A portal outage, timeout or access block MUST be recorded as "could not be checked", never as
  "not found".
- Papers that cannot be parsed, and papers with no grant reference, MUST appear in the output
  with that outcome. Silent omission is prohibited.

Rationale: treating a failed lookup as a negative result would misstate a paper's funding.

### IV. Tested Extraction and Matching

- Code that extracts, normalizes or matches grant identifiers MUST have automated tests covering
  each supported agency format, including malformed and absent references.
- Automated tests MUST NOT depend on live portals. They MUST use saved or synthetic responses.
- Every confirmed extraction or matching error MUST gain a regression test with its fix.

Rationale: identifier formats differ by agency and errors here are plausible-looking, so they
are unlikely to be noticed by reading the output.

### V. Modular, Simple Pipeline

- PDF parsing, reference extraction, portal lookup and reporting MUST be separable stages with
  documented inputs and outputs, each runnable and testable on its own.
- Each agency portal MUST sit behind its own adapter, so that a portal can change or be replaced
  without edits to other stages.
- New dependencies, services or abstractions MUST serve a current requirement.

Rationale: portals change and go offline independently. Isolation keeps one failure from
stopping the rest of the work.

## Data and Access Constraints

- Papers and audit material under `paper_audits/` MUST NOT be committed. Test fixtures MUST be
  synthetic or redistributable.
- Credentials and API keys MUST NOT be committed.
- Automated portal access MUST follow the portal's published terms and rate limits, and SHOULD
  use an official API or bulk download where one exists.
- Portal access prerequisites, such as a required network region, MUST be documented with the
  relevant adapter.
- Portal responses SHOULD be cached with their retrieval date to limit repeat requests and allow
  results to be reproduced.

## Development Workflow and Quality Gates

- Features follow the Spec Kit sequence: specify, plan, tasks, implement.
- Each plan MUST pass the Constitution Check before research begins and again after design.
- Any violation MUST be justified in the plan's Complexity Tracking table, except that
  Principle I permits no exceptions.
- All automated tests MUST pass before a change is merged to `main`.

## Governance

- This constitution takes precedence over other project practices where they conflict.
- Amendments MUST be made by editing this file with a stated reason, a version change, an updated
  Sync Impact Report, and matching updates to affected templates. The project maintainer
  approves amendments.
- Versions follow semantic versioning: MAJOR for removing or redefining a principle
  incompatibly, MINOR for adding or materially expanding a principle or section, PATCH for
  clarifications.
- Compliance MUST be reviewed at each plan's Constitution Check and before each merge to `main`.

**Version**: 1.1.0 | **Ratified**: 2026-12-29 | **Last Amended**: 2026-12-29
