# Quickstart: Paper QRP Audit with Award Linking

This describes intended use. The commands do not exist until the feature is implemented.

## Requirements

- Python 3.12 or later and uv
- Claude Code, signed in (each paper uses some of your Claude allowance)
- Internet access

## Set up

```powershell
uv sync
uv run pytest
```

The tests do not contact any portal or Claude.

## Audit one paper

```powershell
uv run grantworkflow audit PMC10769860
```

Open the file named in the output. This paper cites mainly non-US funders, so expect
"agency not supported" for those references.

## Audit a small set

```powershell
uv run grantworkflow run "social priming" --source pnas --from 2020 --limit 3
```

## Check the result

1. The summary lists every paper considered, with an outcome.
2. Each quote can be found in the paper.
3. Each "verified" award opens to a matching official record.
4. `git status` shows nothing from `paper_audits/`.
5. Running the first command again creates a second file and leaves the first unchanged.

## First real audit

On 2026-12-29 `PMC11032450` was audited. Both NSF awards were verified against NSF records, and all four
quotes were found in PMC's separate plain-text copy. One defect was found and fixed: locations carried a
needless "Main text" prefix. Whether the four indicators deserve attention is for a human reviewer.

## If a run stops

```powershell
uv run grantworkflow resume <run_id>
```
