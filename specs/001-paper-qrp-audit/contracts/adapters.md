# Contract: Internal Adapters

These boundaries let a source, an agency or the screening engine change without edits elsewhere
(Constitution, Principle V).

## PaperSource

- `name`: `pmc` or `pnas`
- `search(criteria) -> SearchResult`: identifiers in order of relevance, the total number of matches, and notes.
  Raises `InvalidQuery` if the source would ignore part of the query and return a broader result.
- `fetch(identifier) -> Paper`
- Raises `NotAvailable` (not in the open-access dataset) or `SourceDown` (failed after retries).

## AwardSource

- `name`: the source name shown in audit files
- `agencies`: the agencies it covers
- `lookup(agency, normalized_number) -> list of Award`
- An empty list means the source answered and has no such award.
- Raises `CouldNotCheck(reason)` for outages, blocks, unreadable responses and coverage limits. It MUST NOT
  return an empty list in these cases.
- Adapters return distinct awards. NIH fiscal-year records are grouped first.

## Screener

- `screen(paper) -> RawScreening`: the answer before its quotes are checked
- Raises `CouldNotAssess(reason)` when the engine fails or its output does not match
  [screening-output.schema.json](screening-output.schema.json) after one retry.
- Raises `ScreenerUnavailable(reason)`, a kind of `CouldNotAssess`, when other papers would fail too, for
  example at a usage limit. The run then stops and can be resumed.
- Quote checking (`check_quotes(raw, paper) -> Screening`) happens outside the screener, so it applies to
  any engine.
- Author names, affiliations, acknowledgments and funding are not sent to the screener, because they should
  not influence its judgment.
