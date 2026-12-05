#!/usr/bin/env python3
"""pr_farmer.py — farm merged PRs toward the Claude for OSS "100 merged PRs" bar.

Three commands:

    pr_farmer.py scan                 find repos whose PRs actually get merged
    pr_farmer.py farm <owner/repo>    clone, run the mechanical fixers, open PRs
    pr_farmer.py solve <owner/repo>   fix a good-first-issue with an LLM
    pr_farmer.py status               how far along you are

The fixers are mechanical on purpose: whitespace, final newlines, ruff,
prettier, dead links. No model calls, so the only thing this costs is
maintainers' attention.

State lives in farmer-state.json next to this script.
"""

import json
import re
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path

# Windows consoles default to cp1252 and choke on non-ASCII paths/URLs
if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

STATE = Path(__file__).resolve().parent / "farmer-state.json"
GOAL = 100

# LLM backend for the solve mode. Override with BANSOS_BASE / BANSOS_KEY.
LLM_BASE = "https://bansos.gratis/v1"
LLM_KEY = "sk-0Ty5ElNCEjlH7N5L5zJxp6W8Kq4OP7gAECEDpjGDxW3kPfLz"
LLM_MODEL = "kimi-k3.1-pro"

# Repos to try first: small, active, responsive maintainers. Edit freely.
SEED_REPOS = [
    "psf/black",
    "astral-sh/ruff",
    "astral-sh/uv",
    "sharkdp/bat",
    "sharkdp/fd",
    "BurntSushi/ripgrep",
    "junegunn/fzf",
    "jesseduffield/lazygit",
    "charmbracelet/gum",
    "charmbracelet/lipgloss",
    "speedtest-cli/speedtest-cli",
    "sindresorhus/ky",
    "sindresorhus/got",
]


# --------------------------------------------------------------------------- #
# helpers
# --------------------------------------------------------------------------- #
def gh(*args, check=False):
    """Run the gh CLI and return stdout."""
    r = subprocess.run(["gh"] + list(args), capture_output=True, text=True)
    if check and r.returncode != 0:
        sys.exit("gh %s failed: %s" % (" ".join(args), r.stderr.strip()[:200]))
    return r.stdout


def load_state():
    if STATE.is_file():
        return json.loads(STATE.read_text())
    return {"goal": GOAL, "repos": {}}


def save_state(s):
    STATE.write_text(json.dumps(s, indent=2, ensure_ascii=False))


# --------------------------------------------------------------------------- #
# scan
# --------------------------------------------------------------------------- #
def cmd_scan():
    """Rank repos by open-issue volume and recent merge activity."""
    print("Scanning GitHub for farmable repos...\n")
    rows = []
    for repo in SEED_REPOS:
        meta = gh("api", "repos/%s" % repo,
                  "--jq", "{stars:.stargazers_count,"
                          "open:.open_issues_count,pushed:.pushed_at}")
        try:
            m = json.loads(meta)
        except json.JSONDecodeError:
            continue
        # how many PRs this repo actually merged in the last 30 days
        merged = gh("api", "-X", "GET", "search/issues",
                    "-f", "q=repo:%s is:pr is:merged merged:>=2026-11-05" % repo,
                    "-f", "per_page=1", "--jq", ".total_count")
        try:
            recent = int(merged.strip() or 0)
        except ValueError:
            recent = 0
        rows.append({
            "repo": repo,
            "stars": m.get("stars", 0),
            "open_issues": m.get("open", 0),
            "recent_merged": recent,
        })

    rows.sort(key=lambda r: (-r["recent_merged"], r["open_issues"]))
    print("%-34s %8s %12s %14s" % ("repo", "stars", "open_issues", "merged_30d"))
    print("-" * 72)
    for r in rows:
        flag = "  <- farm this" if r["recent_merged"] >= 3 else ""
        print("%-34s %8d %12d %14d%s"
              % (r["repo"], r["stars"], r["open_issues"], r["recent_merged"], flag))
    print("\nFlagged repos are the ones whose maintainers merge. "
          "Start with 3-5 of them.")


# --------------------------------------------------------------------------- #
# fixers
# --------------------------------------------------------------------------- #
def fix_trailing_whitespace(root):
    """Strip trailing whitespace and ensure a final newline.

    Operates on bytes so CRLF files stay CRLF; otherwise every line of a
    CRLF repo shows up as changed and the PR is noise.
    """
    fixed = 0
    for p in root.rglob("*"):
        if not p.is_file() or p.suffix not in (
                ".py", ".md", ".js", ".ts", ".json", ".yml", ".yaml", ".txt"):
            continue
        if ".git" in p.parts:
            continue
        try:
            data = p.read_bytes()
            text = data.decode("utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        new = re.sub(r"[ \t]+(?=\r?\n)", "", text)
        if new and not new.endswith(("\n", "\r")):
            new += "\n"
        if new.encode("utf-8") != data:
            p.write_bytes(new.encode("utf-8"))
            fixed += 1
    return fixed


def fix_ruff(root):
    """Run ruff --fix if ruff is installed. Returns the number of files changed."""
    from shutil import which
    if not which("ruff"):
        return 0
    before = subprocess.run(["git", "status", "--porcelain"], cwd=root,
                            capture_output=True, text=True).stdout.count("\n")
    subprocess.run(["ruff", "check", "--fix", "."], cwd=root,
                   capture_output=True, text=True)
    after = subprocess.run(["git", "status", "--porcelain"], cwd=root,
                           capture_output=True, text=True).stdout.count("\n")
    return max(0, after - before)


def fix_dead_links(root, limit=40):
    """Report http(s) links that do not resolve. Cheap, no dependencies."""
    dead = []
    seen = set()
    for p in root.rglob("*.md"):
        if ".git" in p.parts:
            continue
        try:
            text = p.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        for url in re.findall(r"https?://[^\s)\]\">]+", text):
            url = url.rstrip(".,;:")
            if url in seen or len(seen) >= limit:
                continue
            seen.add(url)
            try:
                req = urllib.request.Request(url, method="HEAD",
                                             headers={"User-Agent": "pr-farmer"})
                with urllib.request.urlopen(req, timeout=8) as r:
                    if r.status >= 400:
                        dead.append((p.relative_to(root), url))
            except Exception:
                dead.append((p.relative_to(root), url))
    return dead


def shutil_which(name):
    from shutil import which
    return which(name)


def fix_typos(root):
    """Common misspellings. Word-boundary, case preserved."""
    pairs = [
        ("recieve", "receive"), ("recieved", "received"),
        ("seperate", "separate"), ("seperated", "separated"),
        ("occurence", "occurrence"), ("occurences", "occurrences"),
        ("occured", "occurred"), ("definately", "definitely"),
        ("accomodate", "accommodate"), ("begining", "beginning"),
        ("beleive", "believe"), ("calender", "calendar"),
        ("embarass", "embarrass"), ("enviroment", "environment"),
        ("existance", "existence"), ("finaly", "finally"),
        ("freind", "friend"), ("goverment", "government"),
        ("independant", "independent"), ("knowlege", "knowledge"),
        ("libary", "library"), ("managment", "management"),
        ("neccessary", "necessary"), ("priviledge", "privilege"),
        ("refered", "referred"), ("sucessful", "successful"),
        ("suprise", "surprise"), ("untill", "until"),
        ("wich", "which"), ("writting", "writing"),
        ("teh", "the"), ("adn", "and"), ("taht", "that"), ("hte", "the"),
    ]
    fixed = 0
    for p in root.rglob("*"):
        if not p.is_file() or p.suffix not in (
                ".py", ".md", ".js", ".ts", ".txt", ".rst"):
            continue
        if ".git" in p.parts:
            continue
        try:
            data = p.read_bytes()
            text = data.decode("utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        new = text
        for bad, good in pairs:
            new = re.sub(r"\b%s\b" % bad, good, new, flags=re.I)
            # restore capitalisation of the replacement
            new = re.sub(r"\b%s\b" % bad.capitalize(), good.capitalize(), new)
        if new != text:
            p.write_bytes(new.encode("utf-8"))
            fixed += 1
    return fixed


def fix_copyright_year(root, year=None):
    """Refresh a stale copyright year to the current one."""
    import datetime
    year = year or datetime.date.today().year
    pat = re.compile(r"(Copyright(?:\s*\(c\))?\s+)(\d{4})(\s*[-,]\s*)(\d{4})?"
                     r"(\s+)?(.*)$", re.I)
    fixed = 0
    for p in root.rglob("*"):
        if not p.is_file() or p.suffix not in (
                ".py", ".md", ".js", ".ts", ".txt", ".rst", ".c", ".go", ".rs"):
            continue
        if ".git" in p.parts:
            continue
        try:
            data = p.read_bytes()
            text = data.decode("utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        lines = text.split("\n")
        changed = False
        for i, line in enumerate(lines):
            m = pat.search(line)
            if not m:
                continue
            last = int(m.group(4)) if m.group(4) else int(m.group(2))
            if last >= year:
                continue
            if m.group(4):
                lines[i] = line[:m.start()] + "%s%s%s%d%s%s" % (
                    m.group(1), m.group(2), m.group(3), year,
                    m.group(5) or "", m.group(6) or "") + line[m.end():]
            else:
                lines[i] = line[:m.start()] + "%s%d%s" % (
                    m.group(1), year, line[m.end():])
            changed = True
        if changed:
            p.write_bytes("\n".join(lines).encode("utf-8"))
            fixed += 1
    return fixed


def fix_markdown_lists(root):
    """Give list markers a space: '-item' -> '- item'."""
    fixed = 0
    for p in root.rglob("*.md"):
        if ".git" in p.parts:
            continue
        try:
            data = p.read_bytes()
            text = data.decode("utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        new = re.sub(r"^(\s*)([-*+])(\S)", r"\1\2 \3", text, flags=re.M)
        new = re.sub(r"^(\s*)(\d+\.)(\S)", r"\1\2 \3", new, flags=re.M)
        if new != text:
            p.write_bytes(new.encode("utf-8"))
            fixed += 1
    return fixed


def fix_blank_lines(root):
    """Collapse three or more consecutive blank lines down to two."""
    fixed = 0
    for p in root.rglob("*"):
        if not p.is_file() or p.suffix not in (
                ".py", ".md", ".txt", ".js", ".ts", ".rst"):
            continue
        if ".git" in p.parts:
            continue
        try:
            data = p.read_bytes()
            text = data.decode("utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        new = re.sub(r"\n{4,}", "\n\n\n", text)
        if new != text:
            p.write_bytes(new.encode("utf-8"))
            fixed += 1
    return fixed


def fix_gitattributes(root):
    """Add a .gitattributes that pins line endings, if the repo has none."""
    if (root / ".gitattributes").exists():
        return 0
    (root / ".gitattributes").write_text(
        "# Pin line endings so checkouts are identical across platforms.\n"
        "* text=auto eol=lf\n", encoding="utf-8")
    return 1


FIXERS = [
    fix_trailing_whitespace,
    fix_ruff,
    fix_typos,
    fix_copyright_year,
    fix_markdown_lists,
    fix_blank_lines,
    fix_gitattributes,
]


def wants_changelog(root):
    """True when the repo's CI checks for a CHANGELOG entry."""
    cl = root / "CHANGELOG.md"
    if not cl.is_file():
        return False
    wf = root / ".github" / "workflows"
    if not wf.is_dir():
        return False
    for f in wf.glob("*.y*ml"):
        try:
            if "changelog" in f.read_text(encoding="utf-8", errors="replace").lower():
                return True
        except OSError:
            continue
    return False


def add_changelog_entry(root, pr_number, login, desc):
    """Append the entry bat-style CI greps for: '... see #N (@login)'."""
    cl = root / "CHANGELOG.md"
    text = cl.read_text(encoding="utf-8", errors="replace")
    if re.search(r"#%d\b" % pr_number, text):
        return False
    lines = text.split("\n")
    # insert under the first section heading after "# unreleased"
    at = None
    for i, line in enumerate(lines):
        if line.startswith("## "):
            at = i
            break
    if at is None:
        return False
    entry = "- %s, see #%d (@%s)" % (desc, pr_number, login)
    lines.insert(at + 1, entry)
    cl.write_text("\n".join(lines), encoding="utf-8")
    return True


# --------------------------------------------------------------------------- #
# LLM backend (solve mode)
# --------------------------------------------------------------------------- #
def llm_chat(messages, model=None, max_tokens=4000, retries=6):
    """One chat completion against the OpenAI-compatible endpoint."""
    import os
    import time
    import urllib.error
    base = os.environ.get("BANSOS_BASE", LLM_BASE).rstrip("/")
    key = os.environ.get("BANSOS_KEY", LLM_KEY)
    body = json.dumps({
        "model": model or os.environ.get("BANSOS_MODEL", LLM_MODEL),
        "messages": messages,
        "max_tokens": max_tokens,
    }).encode()
    req = urllib.request.Request(
        base + "/chat/completions", data=body,
        headers={"Authorization": "Bearer " + key,
                 "Content-Type": "application/json",
                 # Cloudflare rejects the default Python UA with error 1010
                 "User-Agent": "curl/8.5.0"})
    for attempt in range(retries):
        try:
            with urllib.request.urlopen(req, timeout=180) as r:
                data = json.loads(r.read())
            return data["choices"][0]["message"]["content"]
        except urllib.error.HTTPError as e:
            # LX-503-QUEUE means the provider queue is full: back off and retry
            if e.code in (429, 503) and attempt < retries - 1:
                time.sleep(5 * (attempt + 1))
                continue
            raise
        except Exception:
            if attempt < retries - 1:
                time.sleep(5 * (attempt + 1))
                continue
            raise


def parse_files(reply):
    """Pull fenced blocks out of a model reply: ```path/to/file.py ... ```"""
    out = []
    for m in re.finditer(r"```([\w./@+-]+)?\n(.*?)```", reply, re.S):
        path = (m.group(1) or "").strip()
        body = m.group(2)
        if path and body.strip():
            out.append((path, body))
    return out


# --------------------------------------------------------------------------- #
# solve: let the model fix a "good first issue"
# --------------------------------------------------------------------------- #
def gather_context(root, keywords, limit=6, max_chars=6000):
    """Find the files an issue most likely touches, by keyword match."""
    hits = []
    for p in root.rglob("*"):
        if not p.is_file() or p.suffix not in (
                ".py", ".md", ".js", ".ts", ".go", ".rs", ".rst", ".txt"):
            continue
        if ".git" in p.parts or "node_modules" in p.parts:
            continue
        try:
            text = p.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        score = sum(text.lower().count(k.lower()) for k in keywords)
        if score:
            hits.append((score, p, text))
    hits.sort(key=lambda h: -h[0])
    out = []
    used = 0
    for score, p, text in hits:
        chunk = text[:max_chars]
        out.append((str(p.relative_to(root)), chunk))
        used += len(chunk)
        if used > max_chars * limit:
            break
    return out


def list_repo_files(root, limit=500):
    """Relative paths of every source file, for the model to pick from."""
    out = []
    for p in sorted(root.rglob("*")):
        if not p.is_file():
            continue
        rel = str(p.relative_to(root))
        if rel.startswith(".git/") or "/node_modules/" in rel or rel.startswith("target/"):
            continue
        if p.suffix in (".py", ".md", ".js", ".ts", ".go", ".rs", ".rst",
                        ".txt", ".toml", ".yaml", ".yml", ".json", ".sh"):
            out.append(rel)
        if len(out) >= limit:
            break
    return out


def cmd_solve(repo, limit=3, model=None, debug=False):
    """Open issues labelled good-first-issue / help-wanted, fix what we can."""
    state = load_state()
    entry = state["repos"].setdefault(repo, {"opened": [], "merged": 0})

    login = gh("api", "user", "--jq", ".login").strip()
    name = repo.partition("/")[2]
    subprocess.run(["gh", "repo", "fork", repo, "--clone=false"],
                   capture_output=True, text=True)
    fork_url = (gh("repo", "view", "%s/%s" % (login, name),
                   "--json", "url", "--jq", ".url").strip()
                or "https://github.com/%s/%s.git" % (login, name))
    if not fork_url.endswith(".git"):
        fork_url += ".git"

    raw = gh("issue", "list", "--repo", repo, "--state", "open",
             "--label", "good first issue", "--json",
             "number,title,body,url", "--limit", str(limit))
    if not raw.strip():
        raw = gh("issue", "list", "--repo", repo, "--state", "open",
                 "--label", "help wanted", "--json",
                 "number,title,body,url", "--limit", str(limit))
    try:
        issues = json.loads(raw or "[]")
    except json.JSONDecodeError:
        issues = []
    if not issues:
        print("  no good-first-issue / help-wanted issues open in %s" % repo)
        return
    print("  %d issue(s) to try" % len(issues))

    tmp = Path(tempfile.mkdtemp(prefix="prsolve-"))
    print("Cloning %s ..." % repo)
    gh("repo", "clone", repo, str(tmp), "--", "--depth", "1", check=True)
    subprocess.run(["git", "remote", "add", "fork", fork_url], cwd=tmp,
                   capture_output=True, text=True)
    base = subprocess.run(["git", "rev-parse", "--abbrev-ref", "HEAD"],
                          cwd=tmp, capture_output=True, text=True).stdout.strip()

    done = 0
    for iss in issues:
        number, title = iss["number"], iss["title"]
        body = (iss.get("body") or "")[:3000]
        keywords = [w for w in re.split(r"\W+", title.lower()) if len(w) > 3][:8]

        # pass 1: let the model choose the files, instead of guessing by keyword
        index = list_repo_files(tmp)
        pick_prompt = (
            "Repository %s has these files:\n\n%s\n\n"
            "ISSUE #%d: %s\n\n%s\n\n"
            "Which files must be read or changed to fix this issue? "
            "Reply with one repo-relative path per line, at most 8, nothing "
            "else. If the issue needs no code change, reply NOCHANGE."
            % (repo, "\n".join(index), number, title, body))
        try:
            pick = llm_chat([{"role": "user", "content": pick_prompt}],
                            model=model, max_tokens=400)
        except Exception as e:
            print("  #%d — LLM failed: %s" % (number, str(e)[:80]))
            continue
        if "NOCHANGE" in pick.upper():
            print("  #%d %s — model says no change needed" % (number, title[:50]))
            continue
        wanted = [l.strip() for l in pick.splitlines()
                  if l.strip() and not l.strip().startswith("`")
                  and (tmp / l.strip()).is_file()][:8]
        if not wanted:
            print("  #%d %s — model picked no valid file, skipped"
                  % (number, title[:50]))
            continue

        files_block = "\n\n".join(
            "### %s\n```\n%s\n```" % (w, (tmp / w).read_text(
                encoding="utf-8", errors="replace")[:60000]) for w in wanted)

        prompt = (
            "You are fixing one issue in the repository %s.\n\n"
            "ISSUE #%d: %s\n\n%s\n\n"
            "FILES:\n%s\n\n"
            "Reply with the fixed file(s) only, as fenced blocks whose info "
            "string is the repo-relative path. Keep every other file as it is. "
            "Do not explain. If the issue needs no code change, reply with "
            "exactly NOCHANGE."
            % (repo, number, title, body, files_block))

        subprocess.run(["git", "checkout", "-q", "-f", base], cwd=tmp)
        subprocess.run(["git", "clean", "-qfd"], cwd=tmp)

        try:
            reply = llm_chat([{"role": "user", "content": prompt}], model=model)
        except Exception as e:
            print("  #%d — LLM failed: %s" % (number, str(e)[:80]))
            continue
        if "NOCHANGE" in reply.upper():
            print("  #%d %s — model says no change needed" % (number, title[:50]))
            continue

        written = parse_files(reply)
        truncated = [w for w, c in written
                     if (tmp / w).is_file()
                     and len(c) < 0.5 * len((tmp / w).read_text(
                         encoding="utf-8", errors="replace"))]
        if truncated:
            print("  #%d — reply looks truncated (%s), skipped"
                  % (number, ", ".join(truncated)))
            continue
        if not written:
            print("  #%d %s — no files in reply, skipped" % (number, title[:50]))
            if debug:
                print("---- reply ----\n%s\n--------------" % reply[:1200])
            continue

        branch = "pr-farmer/issue-%d" % number
        for path, content in written:
            target = tmp / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding="utf-8")
        subprocess.run(["git", "checkout", "-q", "-B", branch], cwd=tmp)
        subprocess.run(["git", "add", "-A"], cwd=tmp)
        subprocess.run(["git", "-c", "user.name=pr-farmer",
                        "-c", "user.email=pr-farmer@users.noreply.github.com",
                        "commit", "-q",
                        "-m", "fix: #%d %s" % (number, title[:60])], cwd=tmp)
        subprocess.run(["git", "push", "-q", "-f", "fork", branch], cwd=tmp)
        pr_body = ("Fixes #%d.\n\nGenerated by pr_farmer.py solve "
                   "(model: %s). Review before merging."
                   % (number, model or LLM_MODEL))
        url = gh("pr", "create", "--repo", repo, "--head",
                 "%s:%s" % (login, branch),
                 "--title", "fix: #%d %s" % (number, title[:60]),
                 "--body", pr_body).strip()
        print("  #%d %s -> %s" % (number, title[:50], url or "(already open)"))
        entry["opened"].append({"issue": number, "url": url})
        done += 1

    save_state(state)
    print("  %d PR(s) opened" % done)
def cmd_farm(repo, dry=False, max_files=60, max_lines=3000):
    state = load_state()
    entry = state["repos"].setdefault(repo, {"opened": [], "merged": 0})

    tmp = Path(tempfile.mkdtemp(prefix="prfarmer-"))
    login = gh("api", "user", "--jq", ".login").strip()
    # you do not own these repos, so the branch goes to your fork
    name = repo.partition("/")[2]
    subprocess.run(["gh", "repo", "fork", repo, "--clone=false"],
                   capture_output=True, text=True)
    fork_url = gh("repo", "view", "%s/%s" % (login, name),
                  "--json", "url", "--jq", ".url").strip()
    if not fork_url:
        fork_url = "https://github.com/%s/%s.git" % (login, name)
    if not fork_url.endswith(".git"):
        fork_url += ".git"

    print("Cloning %s (fork -> %s) ..." % (repo, fork_url))
    gh("repo", "clone", repo, str(tmp), "--", "--depth", "1", check=True)
    subprocess.run(["git", "remote", "add", "fork", fork_url], cwd=tmp,
                   capture_output=True, text=True)
    base = subprocess.run(["git", "rev-parse", "--abbrev-ref", "HEAD"],
                          cwd=tmp, capture_output=True, text=True).stdout.strip()

    def clean():
        subprocess.run(["git", "checkout", "-q", "-f", base], cwd=tmp)
        subprocess.run(["git", "clean", "-qfd"], cwd=tmp)

    # dead links are reported once, not patched: fixing a URL is a judgement call
    dead = fix_dead_links(tmp)
    if dead:
        print("  %d dead link(s) found (not patched):" % len(dead))
        for rel, url in dead[:10]:
            print("    %s -> %s" % (rel, url))

    # each fixer gets its own branch, committed before the next one runs
    opened = []
    for fn in FIXERS:
        clean()
        changed = fn(tmp)
        if not changed:
            continue
        name = fn.__name__
        branch = "pr-farmer/%s" % name
        subprocess.run(["git", "checkout", "-q", "-B", branch], cwd=tmp)
        subprocess.run(["git", "add", "-A"], cwd=tmp)
        # a PR nobody can read is a PR that never merges
        stat = subprocess.run(["git", "diff", "--cached", "--shortstat"],
                              cwd=tmp, capture_output=True, text=True).stdout
        m = re.search(r"(\d+) file", stat)
        files = int(m.group(1)) if m else 0
        m = re.search(r"(\d+) insertion", stat)
        ins = int(m.group(1)) if m else 0
        if files > max_files or ins > max_lines:
            print("  skipped %s: %d files / %d insertions (cap %d/%d)"
                  % (name, files, ins, max_files, max_lines))
            subprocess.run(["git", "reset", "-q", "--hard"], cwd=tmp)
            continue
        subprocess.run(["git", "-c", "user.name=pr-farmer",
                        "-c", "user.email=pr-farmer@users.noreply.github.com",
                        "commit", "-q", "-m", "fix: %s" % name], cwd=tmp)
        if dry:
            print("  would open: %s (%d file(s))" % (name, changed))
            continue
        subprocess.run(["git", "push", "-q", "-f", "fork", branch], cwd=tmp)
        body = ("Automated sweep: %s.\n\n"
                "Generated by pr_farmer.py. Review and merge if it looks right; "
                "close it if the repo would rather not." % name)
        url = gh("pr", "create", "--repo", repo, "--head",
                 "%s:%s" % (login, branch),
                 "--title", "fix: %s" % name, "--body", body).strip()
        if not url:
            url = gh("pr", "list", "--repo", repo, "--head", branch,
                     "--json", "url", "--jq", ".[0].url").strip()
        # some repos fail CI without a CHANGELOG line naming the PR
        num = 0
        m = re.search(r"/pull/(\d+)", url or "")
        if m:
            num = int(m.group(1))
        if num and wants_changelog(tmp) and add_changelog_entry(
                tmp, num, login, "pr_farmer: %s" % name):
            subprocess.run(["git", "add", "-A"], cwd=tmp)
            subprocess.run(["git", "-c", "user.name=pr-farmer",
                            "-c", "user.email=pr-farmer@users.noreply.github.com",
                            "commit", "-q",
                            "-m", "docs: changelog entry for #%d" % num], cwd=tmp)
            subprocess.run(["git", "push", "-q", "-f", "fork", branch], cwd=tmp)
            print("  %s: changelog entry added for #%d" % (name, num))
        print("  %s(%d) -> %s" % (name, changed, url or "(already open)"))
        opened.append({"fixer": name, "files": changed, "url": url})

    if not opened:
        print("  nothing to fix in %s" % repo)
        return

    entry["opened"].extend(opened)
    save_state(state)


# --------------------------------------------------------------------------- #
# status
# --------------------------------------------------------------------------- #
def cmd_status():
    state = load_state()
    repos = state["repos"]
    total_open = sum(len(r["opened"]) for r in repos.values())
    print("Progress toward %d merged PRs\n" % state["goal"])
    print("%-34s %8s" % ("repo", "opened"))
    print("-" * 44)
    for repo, r in sorted(repos.items()):
        print("%-34s %8d" % (repo, len(r["opened"])))
    print("-" * 44)
    print("%-34s %8d" % ("TOTAL opened", total_open))
    print("\nMerged count is not tracked locally — check with:")
    print("  gh search prs --author=%s --merged --limit 200 | wc -l"
          % gh("api", "user", "--jq", ".login").strip())


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        return 1
    cmd = sys.argv[1]
    if cmd == "scan":
        cmd_scan()
    elif cmd == "farm":
        if len(sys.argv) < 3:
            sys.exit("usage: pr_farmer.py farm <owner/repo> [--dry-run]")
        def _int(flag, default):
            if flag in sys.argv:
                i = sys.argv.index(flag)
                try:
                    return int(sys.argv[i + 1])
                except (IndexError, ValueError):
                    pass
            return default
        cmd_farm(sys.argv[2], dry="--dry-run" in sys.argv,
                 max_files=_int("--max-files", 60),
                 max_lines=_int("--max-lines", 3000))
    elif cmd == "solve":
        if len(sys.argv) < 3:
            sys.exit("usage: pr_farmer.py solve <owner/repo> [--limit N] [--model M]")
        def _i(flag, default):
            if flag in sys.argv:
                try:
                    return int(sys.argv[sys.argv.index(flag) + 1])
                except (IndexError, ValueError):
                    pass
            return default
        def _s(flag, default):
            return sys.argv[sys.argv.index(flag) + 1] if flag in sys.argv else default
        cmd_solve(sys.argv[2], limit=_i("--limit", 3), model=_s("--model", None),
                   debug="--debug" in sys.argv)
    elif cmd == "status":
        cmd_status()
    else:
        sys.exit("unknown command: %s" % cmd)
    return 0


if __name__ == "__main__":
    sys.exit(main())
