# grantworkflow

Tie research to federally funded grants.

grantworkflow finds open-access papers, checks the grants they cite against official US award records, and
screens them for signs of [questionable research practices (QRPs)](https://replicationindex.com/2015/01/24/qrps/) such as p-hacking or selective reporting. It
writes one Markdown file per paper, with the evidence and links behind every claim.

This repo uses [Bryce Wang's](https://github.com/brycewang-stanford) [Research Guardian](https://mcpmarket.com/tools/skills/research-guardian-x1-ethics-bias-detection) Claude Code skill to evaluate papers for evidence of questionable research practices.

> **Results are for human review.** An indicator is a passage worth a closer look, often with an innocent
> explanation. It is not a finding of misconduct. Read the paper and the evidence yourself before relying on a
> result or sharing it: audit files name real people.

## Set up

Clone the repository first:

```git clone https://github.com/astrosnat/grantworkflow```

You need [uv](https://docs.astral.sh/uv/), internet access, and [Claude Code](https://claude.com/claude-code),
signed in. uv installs a suitable Python (3.12 or later) if you have none.

```powershell
uv sync
uv run pytest
```

Run every command from the project folder.

## Use

Audit one paper, given as a PMCID, a DOI or an article address:

```powershell
uv run grantworkflow audit PMC10998599
```

Search and audit several papers:

```powershell
uv run grantworkflow run "[your keywords go here]" --from [year] --limit 3
```

Continue a run that stopped. Ctrl+C stops one safely:

```powershell
uv run grantworkflow resume <run_id>
```

| Option for `run` | Meaning |
|------------------|---------|
| `--source pmc` or `--source pnas` | Where to search. Default: both |
| `--from`, `--to` | Publication dates: `YYYY`, `YYYY-MM` or `YYYY-MM-DD` |
| `--limit` | Most papers to audit in total. Default: 10 |
| `--model` | Claude model. Also works with `audit` |

Add `[title]` to a search. Without it, PMC looks for each word anywhere in a paper and finds many unrelated
ones.

## Results

Everything is written to `paper_audits/`, which git ignores:

- `<time>-<PMCID>.md`: one audit. Existing audits are never overwritten.
- `run-<run_id>.md`: what was searched, what happened to each paper, and what needs review.

Each grant reference has one status:

| Status | Meaning |
|--------|---------|
| verified | One official record matches, and fits the paper's dates and its authors or institutions |
| ambiguous | A record may match, but a person should decide. The reason is given |
| not found | The official source answered and has no such award |
| could not be checked | The source failed or does not cover the award. This does not mean the award is missing |
| agency not supported | The funder is not one of the six agencies |

Supported agencies: NIH, NSF, DoD, DoE, NASA and USDA. Records come from NIH RePORTER, NSF Awards and
USAspending.gov.

## Limits

- **Accuracy has not been measured yet.** Do not draw conclusions across many papers.
- Only papers in the PMC open-access dataset can be audited. Paywalls are never bypassed.
- Only the main text is screened, not supplements, data or preregistrations.
- Screening the same paper twice can give different indicators. Quotes are always checked against the paper.
- Some grants from funders outside the six agencies are missed, so "No reference found" does not prove that a
  paper had no funding.
- Awards held by a lead institution that is not on the paper are usually "ambiguous".
- If an award portal is unreachable, use a VPN and set your location to somewhere in the US.

## Privacy and cost

- The paper's title and text, without author names or funding, go to Claude through your own Claude Code account.
  Trial papers used about $0.05 to $0.30 each at list price.
- Searches and award numbers go to NCBI, Amazon (which hosts the PMC dataset), NIH, NSF and USAspending.gov.
  Nothing identifying you is added unless you set `GRANTWORKFLOW_CONTACT` or `NCBI_API_KEY`, which go to NCBI
  only.
- Requests are limited to one per second for each service.

## More

- [Command reference](docs/cli.md)
- [Output format](docs/output-files.md)
- [Ethics statement](docs/ethics.md)

## AI usage declaration

This project was architected by a human, but I used Claude Code to put it all together. I have checked over all documentation myself with my human eyes!

[MIT License](LICENSE)
