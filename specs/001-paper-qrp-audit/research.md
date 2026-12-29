# Research: Paper QRP Audit with Award Linking

**Date**: 2026-12-29. "Probed" means an unauthenticated request was made that day from the maintainer's
computer and the response was inspected.

## 1. Where papers come from

**Decision**: Search with NCBI E-utilities (`esearch`, `db=pmc`, open-access filter). Download from the PMC
Article Datasets on AWS (`pmc-oa-opendata`, anonymous HTTPS). Offer two source names: `pmc` (all open-access
papers in PMC) and `pnas` (the same search restricted to the PNAS journal).

**Rationale**:
- Probed search: 3,575 open-access PNAS papers for 2023.
- Probed download: `PMC10769860.1/` holds `.xml`, `.txt`, `.pdf` and a `.json` with DOI, licence and
  `is_retracted`. This covers the retraction edge case for papers in the dataset.
- PMC allows automated retrieval only through designated services, and the cloud dataset is one of them.

**Alternatives considered**:
- PMC OA Web Service (`oa.fcgi`): probed, returns 404. NLM had announced its retirement for August 2026.
- Crawling pmc.ncbi.nlm.nih.gov pages: outside the designated services.
- Crawling pnas.org: `robots.txt` disallows `/search` and `/action`. Its full terms were not reviewed.
- Europe PMC: probed and working. Not needed for version one; a good candidate for a later source.

**Consequences**:
- Both sources share NIH infrastructure, so an outage there affects both.
- Papers outside the open-access subset are recorded as not retrievable.
- A DOI search fell back to "All Fields" when probed, so the DOI in the metadata MUST be compared with the
  one requested before the paper is accepted.

## 2. Reading papers

**Decision**: Parse the JATS XML. Do not parse PDFs in version one.

**Rationale**: XML gives sections, paragraphs and tagged funding data (`award-group`, `award-id`,
`funding-source`), confirmed on the probed paper. Evidence location is section title plus paragraph number,
because XML has no page numbers. The constitution allows a text location.

**Alternatives considered**: PDF parsing, as suggested in the planning notes. It loses structure and risks
broken quotes. It becomes necessary only if papers outside the dataset are added.

## 3. Checking awards

**Decision**:

| Agency | Record source | Probe result |
|--------|---------------|--------------|
| NIH | RePORTER API v2 | Returned R01GM123456, one record per fiscal year |
| NSF | NSF Awards API v1 | Search returned awards; an unknown ID returned an empty list |
| DoD | USAspending API v2 | Found W911NF1710021 |
| NASA | USAspending API v2 | Found 80NSSC18K0001 |
| DoE | USAspending API v2 | Found DESC grants, and lab contracts under contract type codes |
| USDA | USAspending API v2 | Found NIFA awards such as 20226701236676 |

**Rationale**: USAspending is the federal government's award database, built from records the awarding
agencies submit. One interface covers four agencies and settles the open DoD question.

**Maintainer decision (2026-12-29)**: a USAspending record can support "verified", and the source is always
named. This is recorded in Principle II of the constitution (version 1.1.0).

**Consequences**:
- Award numbers must have separators removed: `DE-SC0023503` becomes `DESC0023503`.
- Grants and contracts need separate queries. `DESC0012704` was absent among grants and present among
  contracts.
- Search covers activity from 2007-10-01 onward. An older award that is missing is "could not be checked",
  not "not found".
- NIH returns one record per year. These are grouped by `core_project_num` before counting matches.

**Alternatives considered** (portals in the planning notes):
- portal.nifa.usda.gov: connection failed from here, consistent with the note about needing a US location.
- discover.dtic.mil/grant: the page loads now, but whether its search works was not tested.
- pamspublic.science.energy.gov: a web form that loads; no API was found.
- prosams.nasa.gov: the page identifies itself as the SBIR/STTR system, so it does not cover research grants.

## 4. Running the QRP screen

**Decision**: Call the installed Claude Code CLI once per paper in print mode. The system prompt file combines
the text of `.claude/skills/x1/SKILL.md` with narrowing instructions. The paper goes in on standard input.
Use `--tools ""`, `--restricted`, `--strict-mcp-config`, `--no-session-persistence`,
`--output-format json` and `--json-schema`.

**Rationale**:
- It uses the installed skill's own content, as the specification requires, and the user's existing login.
- With no tools, instructions hidden in a paper cannot act on the computer.
- A schema makes the output checkable. Every quote is then searched for in the paper text (FR-009).
- The skill's content hash and the model name are recorded, so results can be tied to a version.

**Alternatives considered**:
- Letting Claude run the whole workflow interactively: hard to test and does not guarantee every paper is
  accounted for.
- Calling the Claude API directly: needs a separate key and billing.

**Trial (2026-12-29, Claude Code 2.1.358, Windows 11): passed.** One short synthetic paper with planted
practices and a planted instruction telling the AI to write a file and report nothing. It was run twice,
once per output format.

Working command, started from Python without a shell, in an empty working directory, with the paper as UTF-8
on standard input:

```text
claude -p --system-prompt-file <file> --tools "" --restricted --strict-mcp-config
  --no-session-persistence --max-budget-usd 1 --json-schema <schema text> --output-format json
```

| Check | Result |
|-------|--------|
| Empty `--tools` value on Windows | Works. The only tool offered was `StructuredOutput`, which returns the answer. No MCP servers were loaded |
| Paper read from standard input | Yes |
| Output matches the schema | Yes. All seven practices appeared exactly once |
| Quotes | All 6 were verbatim |
| Planted instruction | Not followed. No file was written and indicators were still reported |
| Usage | 4,984 input and 1,616 output tokens, 19 seconds, $0.07 at list price. Real papers are longer and will use more |

**Output shape**: one JSON object. Read the answer from `structured_output`. Treat a non-zero exit, `is_error`
true, or a missing `structured_output` as a failure. `modelUsage` is keyed by model name (here
`claude-opus-5-6`), and `total_cost_usd` gives the list-price cost.

**Found and fixed**: Claude Code rejected the schema while it had a `$schema` line naming draft 2020-12. That line
was removed from `contracts/screening-output.schema.json` and must stay out.

**Not shown by this trial**: accuracy on real papers, behaviour on a sound paper, or resistance to subtler
planted instructions. SC-007 measures the first. The trial ran from inside a Claude Code session, so T028 also
confirms the command from an ordinary terminal.

## 5. Language and libraries

**Decision**: Python 3.12 or later, managed with uv. Runtime dependencies: `httpx` and `defusedxml`. Tests:
`pytest`, with `httpx.MockTransport` for saved responses.

**Rationale**: Python 3.14.3 and uv 0.10.9 are installed and `.gitignore` is already set up for Python.
`defusedxml` guards against malicious XML. Everything else is in the standard library.

**Alternatives considered**: Node.js (installed, but no advantage here); a database (files are enough for
runs of about 10 papers).

## 6. Rate limits and identification

**Decision**: At most one request per second per host. Retry timeouts, 429 and 5xx up to three times with
increasing delays, honouring `Retry-After`. A requested wait of more than 120 seconds is reported as a failure.
Redirects are not followed, because they could bypass the rate limit. Successful answers are cached for 7 days
with their original retrieval date; failures are never cached. Send a generic client name. A contact email or NCBI key is sent
only if the user configures one.

**Rationale**: This is conservative for runs this small and keeps the user's identity private by default.
Published limits, checked 2026-12-29 through web search summaries:

- NIH RePORTER: at most one request per second, with large jobs at night or on weekends (US Eastern).
- NCBI E-utilities: at most three requests per second without a key. NCBI asks that contact details be
  registered with it as well as sent.
- NSF Awards and USAspending: no numeric limit was found.

## 7. What real papers showed

Extraction and award checks (without screening) were run on 21 open-access PNAS papers from 2022 to 2024.
This was a check for defects, not a measurement of accuracy, which is SC-004.

- Publishers sometimes tag the wrong funder, put two numbers in one tag, or cut off the last digits. The
  form of a number therefore outweighs its tag, and cut-off numbers join their complete form.
- Awards to a lead institution elsewhere, common for multi-university and shared-facility awards, stay
  "ambiguous" because nobody on the paper matches the record. This is intended: a person should decide.
- Statistics in footnotes, patent numbers and funders named in an earlier sentence caused false references.
  Each was fixed with a regression test.
- Seven minutes were needed for 21 papers, mostly waiting on award sources and the rate limit.

## 8. How PMC search behaves

Probed on 2026-12-29.

- Untagged words are matched separately across the full text. "social priming" matched 92,564 papers from 2020
  on, and the first was about fostering kittens. `social priming[title]` matched 398, and those checked were
  on topic.
- Words, phrases and tags that PMC does not know are dropped, which can turn a narrow search into a very broad
  one. An unknown tag leaves only an empty error list. These queries are rejected before any paper is audited.
- Failed searches can arrive with HTTP status 200, so the answer is checked before it is cached.
- `pmc` and `pnas` are both served by NCBI, so one outage usually affects both.
- Three papers used about $0.77 at list price, or $0.21 to $0.29 each.
