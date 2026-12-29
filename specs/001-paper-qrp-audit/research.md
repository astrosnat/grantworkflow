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

**To prove first**: the flags appear in `claude --help` for version 2.1.358, but this combination has not been
run. The first screening task MUST be a small trial, including whether an empty `--tools` value survives
Windows argument passing. Each paper consumes the user's Claude usage.

## 5. Language and libraries

**Decision**: Python 3.12 or later, managed with uv. Runtime dependencies: `httpx` and `defusedxml`. Tests:
`pytest`, with `httpx.MockTransport` for saved responses.

**Rationale**: Python 3.14.3 and uv 0.10.9 are installed and `.gitignore` is already set up for Python.
`defusedxml` guards against malicious XML. Everything else is in the standard library.

**Alternatives considered**: Node.js (installed, but no advantage here); a database (files are enough for
runs of about 10 papers).

## 6. Rate limits and identification

**Decision**: At most one request per second per host. Retry timeouts, 429 and 5xx up to three times with
increasing delays, honouring `Retry-After`. Send a generic client name. A contact email or NCBI key is sent
only if the user configures one.

**Rationale**: This is conservative for runs this small and keeps the user's identity private by default.
Current published limits for each service MUST be checked while its adapter is written.
