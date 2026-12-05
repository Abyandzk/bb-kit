# bb-kit

Scripts for a bug-bounty hunt run by one person and a coding agent.

Nothing here is a framework. These are the eight tools that do the unglamorous
part of a hunt: pacing requests, tracking budgets, diffing responses, firing
synchronized bursts, scaffolding captures, linting evidence, keeping a lead log,
and re-deriving measurements from files instead of memory.

Every script is stdlib-only Python 3. No dependencies.

## The tools

| Script | What it does |
|---|---|
| `pace.py` | Paced requests, 2 req/s default. Writes a capture file per request so every call is reproducible. |
| `budget.py` | Tracks notification and call budgets per target. Programs cap SMS/email; guessing runs you over. |
| `bodydiff.py` | Field-level JSON diff of two responses. A bare `200` proves nothing; diff the body. |
| `burst.py` | HTTP/2 synchronized burst (2-3 identical requests, one release) for TOCTOU tests. |
| `init-capture.py` | Scaffolds a capture tree: one directory per hypothesis, each with a notes skeleton. |
| `evidence-lint.py` | Mechanical self-check before reporting. Catches secrets, unverified IDs, and unchecked severity. |
| `lead-board.py` | Append-only lead log for hypothesis rounds. Duplicate posts collapse into endorsements. |
| `verify-results.py` | Re-derives every quoted measurement from the evidence files, not from memory. |

## pr_farmer.py

A separate tool in the same folder: it farms small mechanical PRs across other
people's repos. Seven fixers, each on its own branch so no PR carries another's
noise:

```
pr_farmer.py scan                 rank repos by PRs actually merged
pr_farmer.py farm <owner/repo>    fork, clone, run fixers, open PRs
pr_farmer.py status               progress toward a target
```

Fixers: trailing whitespace, ruff, common typos, stale copyright year,
markdown list spacing, collapsed blank lines, `.gitattributes`. Each one is
stdlib-only and skips anything bigger than `--max-files` / `--max-lines`,
because a PR nobody can read is a PR that never merges.

## Which tool, and which not to

The mistake is rarely picking the wrong tool. It is reaching for the wrong
default. This table is the discipline.

| You need to... | Use | Do NOT use |
|---|---|---|
| Map a surface with GETs | `pace.py` | a raw curl loop (no pacing, no captures) |
| Read a JS bundle | fetch, then `grep` + `node` | reading the bundle top to bottom |
| Run a browser flow | Playwright | curl (it cannot run JS) |
| Replay your own traffic | a proxy you control | a proxy for anything off-brief |
| Decode a JWT | a local one-liner | an online decoder (never paste a live token) |
| Test a race condition | `burst.py` | two curls by hand (not simultaneous) |
| Compare two responses | `bodydiff.py` | eyeballing two raw bodies |
| Stay inside budget | `budget.py` | guessing |
| Lint evidence before reporting | `evidence-lint.py` | reporting straight |
| Reuse leads across rounds | `lead-board.py` | re-posting the same lead as a new card |
| Check a number is real | `verify-results.py` | quoting a value from memory |

## The rule that makes it work

A finding only counts after four gates:

1. The PoC exists and runs.
2. It reproduces in a clean state (second account, clean snapshot).
3. The behaviour is actually exploitable, not just an error.
4. It triggers as a low-privilege user, not as admin.

Anything that fails a gate goes to a `hallucinations/` folder instead of
`findings/`. That single rule is the reason the system survives contact with a
real program.

## Usage

```bash
python3 tools/pace.py --plan plan.txt --out captures/
python3 tools/bodydiff.py a.json b.json
python3 tools/burst.py --url https://example.com/api/x --n 3
python3 tools/evidence-lint.py captures/ RESULTS.md
python3 tools/verify-results.py RESULTS.md
```

Each script has a docstring with its full flags. Run `python3 tools/<script>.py -h`.

## Scope

Built against fourteen live bug-bounty programs. The scripts are
program-agnostic; the discipline is what transfers.

## License

MIT
