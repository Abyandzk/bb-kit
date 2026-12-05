# TOOLBOX — TimunCode's tools, and when to use each one

**Status:** DRAFT — written by Muse 27 Nov 2026, for BOS to forward. Installed on Timun070 27 Nov 2026 19:11 WITA at /data/home/bug-bounty/TOOLBOX.md (sha256 8d0cda7a…).
**Rule zero:** if you do not know which tool to use, read this file first. If a tool is not in this file, it does not exist on this machine — ask Muse, do not improvise, do not install it yourself.

Every tool below is verified present on Timun070 (tooling audit 27 Nov 2026, verified live by Muse). Versions are stated only where verified. Commands are the minimal working form; the kit's own README has the full flags.

## Part 1 — Decision tree (start here)

| You need to... | Use | Do NOT use |
|---|---|---|
| Map a surface with GETs (routes, headers, status) | curl + `pace.py` | raw curl in a loop (no pacing, no captures) |
| Read a JS bundle (find routes, API paths, config) | curl to fetch, then `grep` + `node` | opening the whole bundle and reading it top to bottom |
| Do a browser flow (signup, JS-heavy page, clicks) | Playwright (python) | curl (it cannot run JS) |
| See and replay your own traffic | Burp via the forwarder (8081) | Burp for anything outside the brief |
| Ask a GraphQL API what it has | curl POST (introspection query) | a GraphQL CLI (none installed) |
| Decode a JWT to see its claims | python3 one-liner (local only) | any online JWT site (never paste a live token anywhere) |
| Test a race condition | `burst.py` | two curls by hand (not simultaneous) |
| Compare two responses (did the server treat A differently?) | `bodydiff.py` | eyeballing two raw bodies |
| Count notifications / stay inside budget | `budget.py` | guessing |
| Lint evidence before reporting | `evidence-lint.py` | reporting straight (secrets/IDs/severity unchecked) |
| Reuse leads across HYP rounds | `lead-board.py` | re-posting the same lead as a new card |
| Check a RESULTS number is real | `verify-results.py` | quoting a value from memory (the 29 Nov error class) |
| Consult a hunting technique before writing a hypothesis | the 250-note library (pick yourself) | asking Muse which notes are relevant (BOS rule, 27 Nov 2026) |
| Reach any target host | scope-gate proxy 8891 (live, tested 27 Nov) | direct connection (bypasses the scope fence) |

## Part 2 — Recon tools

### curl + pace.py — surface mapping (your default)

- curl 8.14.1 (nghttp2 built in). Your default for single requests.
- `pace.py` (`/data/home/bug-bounty/onedoc/kit/pace.py`): 2 req/s default, 0.5 s gap, one capture file per request. Use it for every batch, never a raw loop.
- Pattern: write a plan file first (one request per line: method, URL, headers), then run pace.py with `--plan <plan-file>`. Control first: the first request in a plan is always the control (your own account, or the unauthenticated baseline). Read `kit/README.md` for the exact flags — do not guess them.
- Every batch: own accounts only, in-scope hosts only, paced. If a request returns something unexpected, stop and read the exact response before continuing.

### JS bundle analysis — grep + node

- Fetch the bundle paced (curl, or pace.py), save it to a file. Never analyse a bundle from memory.
- Routes and API paths: `grep -oE '/[a-zA-Z0-9/_.-]{3,}' <bundle.js> | sort -u`
- Interesting words: `grep -oiE '(api|graphql|auth|token|config|secret|password|admin)[a-zA-Z0-9_.-]*' <bundle.js> | sort | uniq -c | sort -rn | head -40`
- Config objects: `grep -oE 'window\.__[A-Z_]+__' <bundle.js> | sort -u` (for example `window.__APP_CONFIG__` — a runtime-config object is a lead, not a finding; read its CONTENTS before claiming anything).
- Source maps: if a `.js.map` exists next to a bundle, fetch it too — it names the original files. If it does not exist, do not assume the bundle is unreadable; grep still works.
- Do NOT use: `strings` (not verified on this machine), any online JS beautifier (never upload target code to a third-party site).

### Playwright — browser flows (signup, JS-heavy pages, clicks)

- Playwright 1.65.2, drives system Chromium 154.0.8037.57 at `/usr/bin/chromium` via `executable_path`. Installed 27 Nov 2026, verified driving Chromium headless.
- Minimal launch (python):
  `from playwright.sync_api import sync_playwright`
  `with sync_playwright() as p: b = p.chromium.launch(executable_path='/usr/bin/chromium', headless=True); pg = b.new_page(); pg.goto('<url>')`
- Use Playwright when the page needs JS to render, or when the flow needs clicks/form fills (signup, booking). Use curl when the target is an API. If you are unsure, try curl first — if the response is a shell that loads JS, switch to Playwright.
- Playwright through the scope-gate (live on 8891): pass `proxy={'server': 'http://127.0.0.1:8891'}` in `chromium.launch()`.
- Playwright does NOT replace Burp: Playwright drives the browser, Burp sees the traffic. They do different jobs.

### Burp — see and replay your own traffic

- Burp v2026.3.3 is running on 127.0.0.1:8080. Forwarder `fwd.cjs` on 127.0.0.1:8081 forwards to Burp. Temurin JDK 21.
- Route traffic through the forwarder: `curl -x http://127.0.0.1:8081 <url>` or Playwright `proxy={'server': 'http://127.0.0.1:8081'}`. The traffic then appears in Burp's Proxy history, where you can inspect and replay it (Repeater).
- Use Burp when you need to see exactly what was sent/received, or to replay one request with one field changed. Do not use Burp as a scanner — scanners are prohibited on most programs, and this machine is not for scanning (Instabox terms).
- HARD BLOCK (23 Nov 2026, system block): the 1Password Burp plugin setup. Do not attempt it in any form — no repeat, no rephrase, no helper. If a task needs it, tell Muse and wait.

### GraphQL — curl POST, no dedicated tool

- No GraphQL CLI is installed. Use curl.
- Introspection (only when the program allows it and the endpoint is in scope): POST the standard introspection query as JSON to the GraphQL endpoint, read the schema from the response. If introspection is disabled, read the schema from the vendor's docs instead — do not force it.
- The endpoint address comes from the docs or the JS bundle, never from guessing.

### JWT decode — python3 one-liner, local only

- No JWT CLI is installed. Decode locally:
  `python3 -c "import base64,sys,json; p=sys.argv[1].split('.')[1]; p+='='*(-len(p)%4); print(json.dumps(json.loads(base64.urlsafe_b64decode(p)),indent=2))" <token>`
- This prints the payload claims only. It does not verify the signature and it does not crack anything.
- Never paste a live token into jwt.io or any other site. Tokens are decoded on this machine only.

## Part 3 — Hypothesis-testing tools

### burst.py — race conditions (the only race tool)

- `/data/home/bug-bounty/onedoc/kit/burst.py`: h2 last-byte sync, burst of 2–3 requests only, `--header-per-stream`. It REFUSES if the connection is not h2 (`selected_alpn_protocol() != "h2"` — that refusal is correct behavior, not a bug).
- Rules (from the D2 enrichment, 27 Nov 2026): control first (one request alone), synchronized release, read the state back after, reproduce at least 3 of 5 times. "Two concurrent POSTs, both 200" proves nothing on its own — jitter looks the same.
- tshark / tcpdump are NOT installed. Install only if a race test actually produces a double-2xx (the condition in AGENTS.md). Do not install them speculatively.

### bodydiff.py — compare two responses

- `/data/home/bug-bounty/onedoc/kit/bodydiff.py` (88 lines). Use it when the question is "did the server treat A differently from B" — feed it the two captured responses, read the diff. Do not eyeball two raw bodies and claim a difference.

### budget.py — notification budget

- `/data/home/bug-bounty/onedoc/kit/budget.py`: 30 notifications total, ~10 per session. It REFUSES over cap (exit 3). Check the budget before any test that can trigger an email/SMS. The budget file is `budget.json` next to the kit.

### The library — technique lookup (pick yourself)

- `/data/home/bug-bounty/playbooks-distilled/` — 250 notes (AgntX 165 + Claude-BugHunter 85), both INDEX files at the root.
- Use it BEFORE writing a hypothesis and AFTER drafting a test plan: find the notes for the vuln class, read them, record which ones you picked and why.
- BOS rule (27 Nov 2026): Muse never tells you which notes are relevant. You choose. If you pick the wrong ones, the gate catches it — that is the point of the test.

## Part 3b — Honesty tools (added 5 Dec 2026, ported from T3MP3ST)

### evidence-lint.py — mechanical self-check BEFORE reporting

- `/data/home/bug-bounty/evidence-lint.py <evidence_dir> [results_file ...]`. Exit 0 = clean, 1 = errors, fix before reporting.
- Six checks: secrets in evidence (error), JSON validity (error), recorded calls missing a status field (warning), results referencing a missing evidence file (error), IDs named in results absent from evidence (error), and — new — **severity provenance cap**: a critical/high/medium claim with no receipt (evidence-file reference or call number) in its own section gets capped to `low`, the assertion preserved. Predictions ("Expected (PROVES)") and conditionals ("naik High kalau...") are exempt; only live assertions are capped.

### lead-board.py — shared lead log across HYP rounds

- `/data/home/bug-bounty/lead-board.py <board.jsonl> {post|claim|release|refute|report}`. One JSONL file per program (e.g. `codingame/lead-board.jsonl`), append-only — the log is the source of truth, projections fold on read.
- `post` a lead with `--where` (endpoint) + `--class` (vuln class) + `--cwe` + `--provenance tool|model`. A duplicate (same `where::CWE::class` key) collapses into an **endorsement** (+smoke), never a second card.
- `claim` is a real compare-and-set: a lead already claimed by another agent is REFUSED (exit 1), not silently overwritten. `refute` only records a vote; the status flips to `refuted` at quorum (default 2 distinct agents).
- `report` prints the bounded situation report: top unclaimed open leads by smoke, char-capped at 4000. Build on tool-proven leads; do not duplicate claimed work.

### verify-results.py — re-derive every quoted number

- `/data/home/bug-bounty/verify-results.py <evidence_dir> <results_file> [...] [--strict]`. The 29 Nov error class was a value miscounted from memory (113 vs 96). This re-derives every measurement claim (content-length, byte counts, lengths/sizes, char counts, status codes) from the evidence files.
- Default mode: the value must appear anywhere in the evidence corpus. `--strict`: it must appear in a file cited within +/-5 lines of the claim. Excluded lines: budget/meta lines (`Budget`, `Terpakai`, dates, `call #N`).
- Exit 1 = at least one unexplained number: re-derive it from evidence, or qualify the claim.

## Part 4 — scope-gate (installing 27 Nov 2026)

- Proxy on 127.0.0.1:8891. Live and tested 27 Nov, ALL target traffic goes through it: `export http_proxy=http://127.0.0.1:8891 https_proxy=http://127.0.0.1:8891` and `export no_proxy=127.0.0.1,localhost`.
- It blocks hosts outside the allowlist, logs every decision, and paces requests (~1 req/s). It does NOT see paths or bodies on HTTPS, and it does NOT inject headers into HTTPS — research headers stay your job.
- Never unset the proxy vars. Never add a direct fallback. A 403 from the gate is a signal, not an obstacle: stop and flag the host to Muse.

## Part 5 — What is NOT on this machine (stop assuming it is)

- tshark / tcpdump — held, conditional on a real double-2xx (see burst.py above).
- sqlmap, nuclei, ffuf, gobuster, amass, subfinder — not installed. Scanners are prohibited on most programs we hunt; we hunt targeted, not by scanning.
- Foundry / any smart-contract toolchain — not installed. The SC lane is not ordered.
- A JWT CLI, a GraphQL CLI, a JS beautifier — not installed. Use the methods in Part 2.
- A second agent that does your thinking — no. You generate hypotheses, Muse gates them. That split is the system.

## Part 6 — Rules (every rule has a date and a reason)

- (27 Nov 2026) If a tool fails, read the EXACT error before retrying. Never repeat a fix three times without reading the output — that cost 30 minutes on tiny-chess round 2 (14 Nov 2026).
- (26 Nov 2026) One-hypothesis-per-write. Long unbroken outputs degenerate — write 3–4 hypotheses per write, then append.
- (23 Nov 2026) A secret VALUE never appears in a command, a file, or a tool-call text. Command lines persist in transcripts.
- (27 Nov 2026) After every batch of work, write a PROGRESS file next to your results (what you did, what you found with file paths, what is next). Never hold state only in chat — the machine suspends every 8h and chat context does not always survive.
- (27 Nov 2026) Never use a tool that is not in this file without asking Muse first. If this file is wrong or incomplete, tell Muse what is missing — do not silently work around it.
