#!/usr/bin/env python3
"""Evidence lint for TimunCode bug-bounty work (BOS 2026-11-30).

Mechanical self-check BEFORE reporting. Catches the recurring error classes
from the PELAJARAN document (15 documented errors, 29-30 Nov 2026).

Usage:
    python3 evidence-lint.py <evidence_dir> [results_file ...]

Checks:
  1. SECRETS (error): plaintext privateKey / PEM private key / password /
     JWT / api key / client secret in any evidence file. Values are NEVER
     printed, only file:line + pattern type.
  2. JSON VALIDITY (error): every .json file must parse.
  3. STATUS FIELD (warning): a .json that looks like a recorded HTTP call
     (has "url") should carry a status / statusCode field.
  4. MISSING REFERENCED FILE (error): every *.json name mentioned in a
     results/HYP file must exist in the evidence dir.
  5. ID CROSS-CHECK (error): every Lightspark ID (AuthMethod:/Session:/
     InternalAccount:/Customer:/Card: + eth address + bare UUID) mentioned
     in a results/HYP file must appear in at least one evidence file.
  6. SEVERITY PROVENANCE CAP (error): a severity claim (critical/high/medium)
     with NO receipt (evidence-file reference or call number) in its line or
     a +/-5-line window INSIDE THE SAME SECTION (markdown header = section
     boundary; a receipt in the previous hypothesis does not vouch here) is
     capped to `low` — the assertion is preserved in the report, but the
     reported severity must not outrank its provenance.
     Ported from T3MP3ST src/operators/index.ts recordFinding() (assertedSeverity).
     low/info need no receipt (already at cap).

Exit code: 0 = no errors (warnings ok), 1 = at least one error.
"""
import base64
import json
import os
import re
import sys

# Reference material, not evidence: the spec YAML and the docs bodies carry
# example tokens/keys by design. Skip them so the lint does not cry wolf.
SKIP_PATH_PATTERNS = [
    re.compile(r'grid-openapi\.yaml$'),
    re.compile(r'/docs-[^/]*\.body$'),
]

SECRET_PATTERNS = [
    ("privateKey", re.compile(r'"privateKey"\s*:\s*"[^"]+"')),
    ("PEM private key", re.compile(r'-----BEGIN (RSA )?PRIVATE KEY-----')),
    ("password value", re.compile(r'"password"\s*:\s*"[^"]+"')),
    ("JWT", re.compile(r'eyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}')),
    ("api key value", re.compile(r'"api[_-]?[Kk]ey"\s*:\s*"[^"]{8,}"')),
    ("client secret", re.compile(r'"client[_-]?[Ss]ecret"\s*:\s*"[^"]+"')),
    ("secret key value", re.compile(r'"secret[_-]?[Kk]ey"\s*:\s*"[^"]+"')),
    ("Authorization Bearer", re.compile(r'Authorization["\s:]+Bearer\s+[A-Za-z0-9._-]{20,}')),
]

ID_PATTERNS = [
    re.compile(r'(AuthMethod:[0-9a-f-]{36})'),
    re.compile(r'(Session:[0-9a-f-]{36})'),
    re.compile(r'(InternalAccount:[0-9a-f-]{36})'),
    re.compile(r'(Customer:[0-9a-f-]{36})'),
    re.compile(r'(Card:[0-9a-f-]{36})'),
    re.compile(r'(Platform:[0-9a-f-]{36})'),
    re.compile(r'(Request:[0-9a-f-]{36})'),
    re.compile(r'(0x[0-9a-fA-F]{40})'),
    re.compile(r'\b([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})\b'),
]

FILE_REF_PATTERN = re.compile(r'([A-Za-z0-9_][A-Za-z0-9_.\-]*\.json)')

# --- check 6: severity provenance cap (ported from T3MP3ST recordFinding) ---
SEVERITY_TOKENS = ("critical", "high", "medium", "low", "info")
# Severity mentioned in a SEVERITY CONTEXT counts regardless of case.
SEVERITY_CONTEXT = re.compile(r'severit|severity|\bsev\b', re.I)
# A standalone Capitalized token ("| High |", "(data leak, High)") is a claim too.
SEVERITY_CAP = {"critical": "low", "high": "low", "medium": "low"}
# Receipt = evidence-file reference or call number, anywhere in the window.
RECEIPT_PATTERNS = [
    re.compile(r'ev/[\w.\-]+'),
    re.compile(r'[A-Za-z0-9_][\w.\-]*\.(?:json|hdr|body|txt|md|yaml|csv|har|log|pyc)\b'),
    re.compile(r'call\s*#\d+'),
    re.compile(r'\(#\d+\)'),
]
# Lines that are NOT a live severity assertion:
#  - meta: discussing the cap itself (capped/asserted/provenance/receipt/downgrade)
#  - prediction: HYP "Expected (PROVES/KILLS)" severities are plans, not claims
#  - conditional: "naik High kalau X", "baru layak kalau terbukti" — future tense
CAP_META = re.compile(
    r'\b(capped|asserted|provenance|receipt|downgrade|expected|proves|kills|kalau|jika|bila)\b', re.I)
SEV_WINDOW = 5  # +/- lines searched for a receipt, same discipline as check 4-5


def is_skipped_reference(path):
    """True for reference material (spec/docs examples), not evidence."""
    return any(p.search(path) for p in SKIP_PATH_PATTERNS)


def severity_claims(line):
    """Severity tokens claimed on this line: strong-context (any case) or
    standalone Capitalized token (table cell / parenthetical finding severity)."""
    if CAP_META.search(line):
        return []
    toks = set()
    if SEVERITY_CONTEXT.search(line):
        for t in SEVERITY_TOKENS:
            if re.search(rf'\b{t}\b', line, re.I):
                toks.add(t)
    for t in SEVERITY_TOKENS:
        if re.search(rf'\b{t.capitalize()}\b', line):
            toks.add(t)
    return sorted(toks)


def has_receipt(text):
    """True if any receipt pattern (evidence file / call number) appears."""
    return any(p.search(text) for p in RECEIPT_PATTERNS)


def _is_dummy_jwt(token):
    """True if the JWT is a hand-made dummy (not a real secret).

    The ONLY reliable dummy marker is the literal word "dummy" inside the
    decoded payload or signature (e.g. signature "dummy-signature-r8").
    "example.com" / "test-client" are NOT markers: real sandbox tokens
    carry them too (the sandbox issuer is a placeholder), and they are
    still functional credentials that must not sit in evidence files.
    """
    try:
        parts = token.split(".")
        decoded = ""
        for seg in parts[1:]:
            seg += "=" * (-len(seg) % 4)
            decoded += base64.urlsafe_b64decode(seg).decode("utf-8", "replace").lower()
        return "dummy" in decoded
    except Exception:
        return False


def scan_secrets(path, text):
    """Return list of (lineno, pattern_name) for secret matches. Never returns values."""
    if is_skipped_reference(path):
        return []
    hits = []
    for lineno, line in enumerate(text.splitlines(), 1):
        # Dummy/test tokens (e.g. "dummy-signature-r8") are not real secrets.
        if "dummy" in line.lower():
            continue
        for name, pat in SECRET_PATTERNS:
            m = pat.search(line)
            if not m:
                continue
            if name == "JWT" and _is_dummy_jwt(m.group(0)):
                continue
            hits.append((lineno, name))
            break  # one hit per line is enough
    return hits


def main():
    if len(sys.argv) < 2:
        print("usage: evidence-lint.py <evidence_dir> [results_file ...]", file=sys.stderr)
        return 2
    evdir = sys.argv[1]
    results_files = sys.argv[2:]

    errors = []
    warnings = []

    if not os.path.isdir(evdir):
        print(f"ERROR: evidence dir not found: {evdir}")
        return 1

    # --- gather evidence files ---
    ev_files = []
    for root, _dirs, files in os.walk(evdir):
        for f in sorted(files):
            ev_files.append(os.path.join(root, f))

    # --- checks 1-3: per evidence file ---
    ev_texts = {}  # path -> text (for id cross-check)
    for path in ev_files:
        try:
            with open(path, "r", errors="replace") as fh:
                text = fh.read()
        except OSError as e:
            errors.append(f"{path}: unreadable ({e})")
            continue
        ev_texts[path] = text

        # 1. secrets
        for lineno, name in scan_secrets(path, text):
            errors.append(f"{path}:{lineno}: SECRET ({name}) -- strip before saving")

        # 2. JSON validity + 3. status field
        if path.endswith(".json"):
            try:
                data = json.loads(text)
            except json.JSONDecodeError as e:
                errors.append(f"{path}: INVALID JSON ({e})")
                continue
            if isinstance(data, dict) and "url" in data:
                has_status = any(k in data for k in ("status", "statusCode", "status_code"))
                if not has_status:
                    resp = data.get("response")
                    if isinstance(resp, dict):
                        has_status = any(k in resp for k in ("status", "statusCode", "status_code"))
                if not has_status:
                    warnings.append(f"{path}: no status field (recorded call without a status code)")

    # --- checks 4-5: against results/HYP files ---
    ev_names = {os.path.basename(p) for p in ev_files}
    ev_blob = "\n".join(ev_texts.values())
    for rpath in results_files:
        try:
            with open(rpath, "r", errors="replace") as fh:
                rtext = fh.read()
        except OSError as e:
            errors.append(f"{rpath}: unreadable ({e})")
            continue
        # 4. missing referenced file
        for ref in sorted(set(FILE_REF_PATTERN.findall(rtext))):
            if ref not in ev_names:
                errors.append(f"{rpath}: references missing evidence file {ref}")
        # 5. id cross-check
        for pat in ID_PATTERNS:
            for ident in sorted(set(pat.findall(rtext))):
                if ident not in ev_blob:
                    errors.append(f"{rpath}: ID {ident} not found in any evidence file")
        # 6. severity provenance cap (section-aware: a receipt in another
        #    section — e.g. the previous hypothesis — does not vouch here)
        rlines = rtext.splitlines()
        sec_start = [0] * len(rlines)
        cur = 0
        for i, ln in enumerate(rlines):
            if ln.lstrip().startswith("#"):
                cur = i
            sec_start[i] = cur
        for i, line in enumerate(rlines):
            for tok in severity_claims(line):
                if tok not in SEVERITY_CAP:
                    continue  # low/info are already at the cap
                lo = max(sec_start[i], i - SEV_WINDOW)
                hi = min(len(rlines) - 1, i + SEV_WINDOW)
                window = "\n".join(rlines[lo:hi + 1])
                if not has_receipt(window):
                    errors.append(
                        f"{rpath}:{i + 1}: SEVERITY CAP -- '{tok}' has no receipt within "
                        f"its section (+/-{SEV_WINDOW} lines): cap to 'low', keep '{tok}' as asserted severity"
                    )

    # --- report ---
    for w in warnings:
        print(f"WARN: {w}")
    for e in errors:
        print(f"ERROR: {e}")
    n_err = len(errors)
    n_warn = len(warnings)
    print(f"\nchecked {len(ev_files)} evidence files, {len(results_files)} results files: "
          f"{n_err} error(s), {n_warn} warning(s)")
    if n_err:
        print("LINT FAILED -- fix errors before reporting.")
        return 1
    print("LINT PASSED.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
