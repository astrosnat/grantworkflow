# Data Model: Paper QRP Audit with Award Linking

Records are held in memory and written to files. There is no database.

## Paper

| Field | Rule |
|-------|------|
| pmcid | Required, `PMC` plus digits. Used to detect duplicates |
| version | Dataset version number |
| doi, pmid | Optional |
| title, authors, affiliations | From the XML. Missing values are shown as "not stated" |
| published | Date, possibly only year or year and month |
| source_names | One or more of `pmc`, `pnas` |
| source_url, licence, retracted | From dataset metadata |
| notices | Correction or retraction notices found |
| paragraphs | Ordered list of section title, paragraph number and text |
| funding | Funder and number pairs tagged by the publisher. Either may be wrong, truncated or missing |
| has_body | False when only an abstract is available |

## GrantReference

| Field | Rule |
|-------|------|
| mentions | One or more of printed text and location. Printed text is verbatim and never altered. Location is section and paragraph, or `funding metadata` |
| funder_printed | Funder name as printed, if any |
| agency | NIH, NSF, DoD, DoE, NASA, USDA or none |
| normalized | Award number in the agency's lookup format, or none if it cannot be formed |
| status | See below |
| status_reason | Required unless the status is `verified` |
| awards | Matching Award records, zero or more |

References with the same agency and normalized number are merged, keeping every location.

### Award status

Rules are applied in order. The first that fits decides.

| Status | Rule |
|--------|------|
| agency not supported | The funder is identified and is not one of the six agencies |
| ambiguous | The agency is unknown, or the number is too incomplete to look up |
| could not be checked | The lookup failed after retries, was blocked, or falls outside the source's coverage |
| not found | The lookup succeeded, covers the award's period, and returned nothing |
| ambiguous | More than one distinct award matches, or the single match fails a fit check |
| verified | Exactly one award matches and passes the fit checks |

**Fit checks**: the agency matches; publication is not before the award start or more than five years after
its end; and an investigator is among the authors or the recipient is among the affiliations. A check whose
data is missing is skipped and noted. If neither the investigator nor the recipient can be compared, the
result is ambiguous.

A paper with no references has the paper-level status "no reference found".

## Award

| Field | Rule |
|-------|------|
| award_number, agency | Required |
| title, recipient, investigators, start, end | As given by the record |
| record_source | `NIH RePORTER`, `NSF Awards` or `USAspending` |
| official | True for these three. False for any future secondary source, which can never yield `verified` |
| record_url, retrieved_at | Required |

## Screening

| Field | Rule |
|-------|------|
| state | `complete` or `could not be assessed`, with a reason |
| results | Exactly one per practice when complete |
| skill_hash, model, screened_at | Required when complete |
| discarded_quotes | Count of indicators dropped because the quote was not in the paper |

**Practices**: p-hacking, HARKing, selective reporting, optional stopping, outcome switching, suspicious
rounding, cherry-picking.

**Result per practice**: `indicator found`, `none identified`, `could not be assessed` or
`not applicable`. If every indicator for a practice is discarded, its result becomes
`could not be assessed`, not `none identified`.

## QRPIndicator

| Field | Rule |
|-------|------|
| practice | One of the seven |
| quote | Must occur in one paragraph after normalizing whitespace, quotation marks and dashes |
| location | Set by the program from the matched paragraph, not by the model |
| reasoning | Required |
| severity | high, medium or low |

## Run

| Field | Rule |
|-------|------|
| run_id | Start time in UTC, `YYYYMMDDTHHMMSSZ`, with `-2`, `-3` and so on if already taken |
| criteria | Query, sources, dates and limit. For a single paper, the identifier as given |
| items | One per paper considered: identifier, outcome, reason, points for review, audit file path |
| model | The Claude model requested, if any, so that resuming uses the same one |
| problems, notes | Sources that failed, and search notes |
| started_at, finished_at | `finished_at` is empty while incomplete |

**Item outcomes**: `pending` → `audited`, `audited with gaps`, `not retrieved` or `failed`.
`audited with gaps` means a file exists but screening or an award lookup could not be completed.
State is saved after every paper. Resuming processes only `pending` items. If the screener becomes unavailable,
the run stops and the current paper stays `pending`.
