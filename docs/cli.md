# Contract: Command Line

## Commands

```text
grantworkflow audit <paper> [--model NAME]
grantworkflow run <query> [--source pmc|pnas]... [--from DATE] [--to DATE] [--limit N] [--model NAME]
grantworkflow resume <run_id>
grantworkflow --help
```

- `<paper>`: a PMCID, a DOI, or a PMC or DOI web address.
- `--source`: repeatable. Default is both.
- `--from`, `--to`: `YYYY`, `YYYY-MM` or `YYYY-MM-DD`.
- `<query>`: PMC search syntax. Without a tag such as `[title]`, each word may occur anywhere in the paper.
  A query is rejected if PMC would ignore part of it and search more broadly.
- `--limit`: a whole number of at least 1. Default 10. Applies to the total papers considered across sources.
  Sources take turns, most relevant papers first.
- `--model`: passed to Claude Code. Default is the user's Claude Code setting. `resume` uses the original choice.
- `resume` processes only papers that are still pending. Papers that failed or have gaps are not retried; audit
  them again with `audit`. A finished run is reported as finished and left unchanged.

## Output

- Standard output: one line per paper with its outcome and file path, then the summary path. `audit` writes a
  summary too.
- Standard error: progress and problems.

## Exit codes

| Code | Meaning |
|------|---------|
| 0 | Every paper was audited, or the search matched nothing |
| 1 | The run finished, but a source was down, or some papers failed, were not retrieved, or have gaps |
| 2 | Invalid arguments, query or run ID. Nothing was processed |
| 3 | The run could not start or continue: Claude Code is missing, signed out or at its usage limit, every source is down, a file could not be written, or the user stopped it |

When a run stops with code 3 after it has begun, standard error gives the `resume` command.

## Optional settings (environment variables)

| Name | Effect |
|------|--------|
| `NCBI_API_KEY` | Sent to NCBI only |
| `GRANTWORKFLOW_CONTACT` | Contact address sent to NCBI only. Unset means none is sent |
