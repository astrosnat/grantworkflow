# Contract: Internal Adapters

These boundaries let a source, an agency or the screening engine change without edits elsewhere
(Constitution, Principle V).

## PaperSource

- `search(criteria) -> list of paper identifiers`
- `fetch(identifier) -> Paper`
- Raises `NotAvailable` (not in the open-access dataset) or `SourceDown` (failed after retries).

## AwardSource

- `agencies`: the agencies it covers
- `lookup(agency, normalized_number) -> list of Award`
- An empty list means the source answered and has no such award.
- Raises `CouldNotCheck(reason)` for outages, blocks, unreadable responses and coverage limits. It MUST NOT
  return an empty list in these cases.
- Adapters return distinct awards. NIH fiscal-year records are grouped first.

## Screener

- `screen(paper) -> Screening`
- Raises `CouldNotAssess(reason)` when the engine fails or its output does not match
  [screening-output.schema.json](screening-output.schema.json) after one retry.
- Quote checking happens outside the screener, so it applies to any engine.
