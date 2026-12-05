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

`TOOLBOX.md` is the decision tree: which tool to reach for, and which one not to.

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

Built against fourteen live bug-bounty programs: 1Password, CM.com, Lightspark,
OneDoc, GroveX, Algolia, Box, Wolt, YesWeHack, and others. The scripts are
program-agnostic; the discipline is what transfers.

## License

MIT
