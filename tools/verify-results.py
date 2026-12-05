#!/usr/bin/env python3
"""Re-derive measurement claims in RESULTS files from the evidence corpus
(BOS 2026-12-05, pattern: T3MP3ST scripts/verify-claims.mjs).

The 29 Nov error class: a value miscounted from memory (signature length
"113" vs measured 96). This script makes every quoted measurement re-derive
from the evidence files instead of from memory.

Checks:
  1. MEASUREMENT CLAIMS (error): numbers in measurement contexts —
     content-length: N / N byte(s) / length|size|ukuran|panjang|signature|
     chars|karakter N — must appear in the evidence corpus.
       default    : the number appears in ANY evidence file.
       --strict   : the number appears in a file CITED within +/-5 lines
                    (ev/... or *.hdr|body|json|txt|md reference).
  2. STATUS CLAIMS (error): a 3-digit code after "status" / "HTTP/x.y"
     must appear in the evidence corpus.
  3. CITED INVENTORY (info): how many distinct evidence files the RESULTS
     cite (existence itself is evidence-lint's job, check 4).

Excluded lines (budget/meta, not measurements): lines containing
Budget / Terpakai / Tanggal / "call #N" / dates.

Usage:
    python3 verify-results.py <evidence_dir> <results_file> [... --strict]

Exit code: 0 = every claim re-derives, 1 = at least one unexplained number.
"""
import os
import re
import sys

# --- measurement patterns: (regex, label) ---
MEASUREMENT_PATTERNS = [
    (re.compile(r'content[-_]length\D{0,6}(\d[\d,]*)', re.I), "content-length"),
    (re.compile(r'(\d[\d,]*)\s*bytes?\b', re.I), "byte count"),
    (re.compile(r'\b(?:signature|panjang|length|size|ukuran)\D{0,15}?(\d[\d,]+)\b', re.I), "length/size"),
    (re.compile(r'\b(\d[\d,]+)\s*(?:chars?|karakter|karakte\w*)\b', re.I), "char count"),
]
STATUS_PATTERN = re.compile(r'(?:status(?:\s*code)?|HTTP/[\d.]+)\s*[:=]?\s*(\d{3})\b', re.I)
# Lines that are budget/meta, not measurements.
EXCLUDE_LINE = re.compile(r'\b(budget|terpakai|tanggal)\b|\(#\d+\)|call\s*#\d+|\b20\d\d-\d\d-\d\d\b', re.I)
# Evidence-file citation (for --strict window matching).
CITE_PATTERN = re.compile(r'(?:ev/)?[A-Za-z0-9_][\w.\-]*\.(?:json|hdr|body|txt|md|yaml|csv|har|log)\b')
WINDOW = 5


def normalize(num_str):
    """'730,041' -> '730041'. Comparisons are string-exact after this."""
    return num_str.replace(",", "")


def load_corpus(evdir):
    """path -> text for every file under the evidence dir."""
    corpus = {}
    for root, _dirs, files in os.walk(evdir):
        for f in sorted(files):
            p = os.path.join(root, f)
            try:
                with open(p, "r", errors="replace") as fh:
                    corpus[p] = fh.read()
            except OSError:
                pass
    return corpus


def numbers_in(text):
    """All normalized number tokens present in a text blob (for membership checks)."""
    return set(re.findall(r'\d[\d,]*', text))


def main():
    argv = [a for a in sys.argv[1:]]
    strict = "--strict" in argv
    argv = [a for a in argv if a != "--strict"]
    if len(argv) < 2:
        print("usage: verify-results.py <evidence_dir> <results_file> [...] [--strict]", file=sys.stderr)
        return 2
    evdir, results_files = argv[0], argv[1:]

    if not os.path.isdir(evdir):
        print(f"ERROR: evidence dir not found: {evdir}")
        return 1

    corpus = load_corpus(evdir)
    blob_nums = set()
    for text in corpus.values():
        blob_nums |= numbers_in(text)

    errors = []
    checked = 0
    rederived = 0
    cited_files = set()

    for rpath in results_files:
        try:
            with open(rpath, "r", errors="replace") as fh:
                rtext = fh.read()
        except OSError as e:
            errors.append(f"{rpath}: unreadable ({e})")
            continue
        rlines = rtext.splitlines()
        base = os.path.basename(rpath)

        # inventory: distinct evidence files cited (for the summary)
        for m in CITE_PATTERN.finditer(rtext):
            cited_files.add(os.path.basename(m.group(0)))

        for i, line in enumerate(rlines):
            if EXCLUDE_LINE.search(line):
                continue
            lo = max(0, i - WINDOW)
            window_lines = rlines[lo:i + WINDOW + 1]
            window = "\n".join(window_lines)

            # which evidence files are cited in this window (strict mode)
            cited_in_window = set()
            if strict:
                for m in CITE_PATTERN.finditer(window):
                    name = os.path.basename(m.group(0))
                    for p in corpus:
                        if os.path.basename(p) == name:
                            cited_in_window.add(p)
                window_nums = set()
                for p in cited_in_window:
                    window_nums |= numbers_in(corpus[p])
            else:
                window_nums = blob_nums

            # 1. measurement claims
            seen = set()
            for pat, label in MEASUREMENT_PATTERNS:
                for m in pat.finditer(line):
                    val = normalize(m.group(1))
                    if not val or (i, val) in seen:
                        continue
                    seen.add((i, val))
                    checked += 1
                    if val in window_nums:
                        rederived += 1
                    else:
                        where = "cited files" if strict else "evidence corpus"
                        errors.append(f"{base}:{i + 1}: {label} '{m.group(0).strip()[:40]}' "
                                      f"— value {val} not found in {where}")

            # 2. status claims
            for m in STATUS_PATTERN.finditer(line):
                val = m.group(1)
                if (i, val) in seen:
                    continue
                seen.add((i, val))
                checked += 1
                if val in window_nums:
                    rederived += 1
                else:
                    where = "cited files" if strict else "evidence corpus"
                    errors.append(f"{base}:{i + 1}: status '{val}' not found in {where}")

    n_cited = len([c for c in cited_files if any(os.path.basename(p) == c for p in corpus)])
    print(f"checked {checked} measurement/status claim(s) across "
          f"{len(results_files)} results file(s), mode={'strict (cited +/-5 lines)' if strict else 'corpus (any evidence file)'}: "
          f"{rederived} re-derived, {len(errors)} unexplained.")
    print(f"distinct evidence files cited: {len(cited_files)} ({n_cited} exist in {evdir})")
    for e in errors:
        print(f"ERROR: {e}")
    if errors:
        print("\nVERIFY FAILED -- re-derive the number from evidence, or qualify the claim.")
        return 1
    print("VERIFY PASSED — every quoted measurement re-derives from evidence.")
    return 0


if __name__ == "__main__":
    sys.exit(main())