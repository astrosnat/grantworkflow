# Contract: Command Line

## Commands

```text
grantworkflow audit <paper> [--model NAME]
grantworkflow run <query> [--source pmc|pnas]... [--from DATE] [--to DATE] [--limit N] [--model NAME]
grantworkflow resume <run_id>
```

- `<paper>`: a PMCID, a DOI, or a PMC or DOI web address.
- `--source`: repeatable. Default is both.
- `--from`, `--to`: `YYYY`, `YYYY-MM` or `YYYY-MM-DD`.
- `<query>`: PMC search syntax. Without a tag such as `[title]`, each word may occur anywhere in the paper.
  A query is rejected if PMC would ignore part of it and search more broadly.
- `--limit`: a whole number of at least 1. Default 10. Applies to the total papers considered across sources.
  Sources take turns, most relevant papers first.
- `--model`: passed to Claude Code. Default is the user's Claude Code setting.

## Output

- Standard output: one line per paper with its outcome and file path, then the summary path. `audit` writes a
  summary too.
- Standard error: progress and problems.

## Exit codes

| Code | Meaning |
|------|---------|
| 0 | Every paper was audited, or the search matched nothing |
| 1 | The run finished, but a source was down, or some papers failed, were not retrieved, or have gaps |
| 2 | Invalid arguments or query. Nothing was processed |
| 3 | The run could not start or continue, for example Claude Code is missing or every source is down |

## Optional settings (environment variables)

| Name | Effect |
|------|--------|
| `NCBI_API_KEY` | Sent to NCBI only |
| `GRANTWORKFLOW_CONTACT` | Contact address sent to NCBI only. Unset means none is sent |
