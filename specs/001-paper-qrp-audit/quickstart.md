# Quickstart: Paper QRP Audit with Award Linking

All commands work. See `contracts/cli.md` for every option.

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

Open the file named in the output. This paper cites 11 grants from Chinese funders, so expect
"agency not supported" for each. For verified US awards, try `PMC11032450` (NSF) or `PMC10998599` (USDA).

## Audit a small set

```powershell
uv run grantworkflow run "social priming[title]" --from 2020 --limit 3
```

Without `[title]`, PMC looks for each word anywhere in a paper, which finds many unrelated papers. Windows
PowerShell 5.1 removes quotation marks inside an argument, so exact phrases in quotation marks do not work there.

## Check the result

1. The summary lists every paper considered, with an outcome.
2. Each quote can be found in the paper.
3. Each "verified" award opens to a matching official record.
4. `git status` shows nothing from `paper_audits/`.
5. Running the first command again creates a second file and leaves the first unchanged. Its indicators may
   differ, because Claude does not give identical answers each time.

## First real audit

On 2026-12-29 `PMC11032450` was audited. Both NSF awards were verified against NSF records, and all four
quotes were found in PMC's separate plain-text copy. One defect was found and fixed: locations carried a
needless "Main text" prefix. Whether the four indicators deserve attention is for a human reviewer.

## Walkthrough with real services

On 2026-12-29 every command on this page was run on Windows 11. Setup, `audit` and `resume` ran in PowerShell
5.1. The search and the Ctrl+C test were started by a helper script with the same arguments.

- Six audits of five papers were written. All 36 quotes were found in PMC's separate plain-text copies.
- The first audit file was unchanged after the second audit of the same paper, and git showed nothing from
  `paper_audits/`.
- None of these papers cites a supported US agency, so award verification was not exercised here. It was in
  earlier runs: 2 NSF awards in `PMC11032450`, and 10 federal awards in `PMC11621624` and `PMC10998599`.
- **Defect found, not yet fixed (T044)**: `PMC9982082` (Austrian Science Fund, W1262-B29) and `PMC7293254`
  (Italian PRIN grant) are reported as "No reference found". Both grants appear only in the text, not in the
  publisher's funding tags.

## If a run stops

```powershell
uv run grantworkflow resume <run_id>
```

The run ID is in the name of the summary file, which is marked "INCOMPLETE". Finished audits are kept. Press
Ctrl+C to stop a run yourself.
