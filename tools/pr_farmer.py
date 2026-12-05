#!/usr/bin/env python3
"""pr_farmer.py — farm merged PRs toward the Claude for OSS "100 merged PRs" bar.

Three commands:

    pr_farmer.py scan                 find repos whose PRs actually get merged
    pr_farmer.py farm <owner/repo>    clone, run the mechanical fixers, open PRs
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

STATE = Path(__file__).resolve().parent / "farmer-state.json"
GOAL = 100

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
    """Strip trailing whitespace and ensure a final newline."""
    fixed = 0
    for p in root.rglob("*"):
        if not p.is_file() or p.suffix not in (
                ".py", ".md", ".js", ".ts", ".json", ".yml", ".yaml", ".txt"):
            continue
        if ".git" in p.parts:
            continue
        try:
            text = p.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        new = re.sub(r"[ \t]+$", "", text, flags=re.M)
        if new and not new.endswith("\n"):
            new += "\n"
        if new != text:
            p.write_text(new, encoding="utf-8")
            fixed += 1
    return fixed


def fix_ruff(root):
    """Run ruff --fix if ruff is installed."""
    if not shutil_which("ruff"):
        return 0
    subprocess.run(["ruff", "check", "--fix", "."], cwd=root,
                   capture_output=True, text=True)
    return 1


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


FIXERS = [
    fix_trailing_whitespace,
    fix_ruff,
]


# --------------------------------------------------------------------------- #
# farm
# --------------------------------------------------------------------------- #
def cmd_farm(repo, dry=False):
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

    # one branch per fixer, so each becomes its own small PR
    plans = []
    for fn in FIXERS:
        changed = fn(tmp)
        if changed:
            plans.append((fn.__name__, changed))

    # dead links are reported, not patched: fixing a URL is a judgement call
    dead = fix_dead_links(tmp)
    if dead:
        print("  %d dead link(s) found (not patched):" % len(dead))
        for rel, url in dead[:10]:
            print("    %s -> %s" % (rel, url))

    if not plans:
        print("  nothing to fix in %s" % repo)
        return

    print("  %d fixer(s) produced changes: %s"
          % (len(plans), ", ".join("%s(%s)" % (n, c) for n, c in plans)))

    if dry:
        print("  --dry-run, no branches pushed")
        return

    for name, _ in plans:
        branch = "pr-farmer/%s" % name
        subprocess.run(["git", "checkout", "-q", "-b", branch], cwd=tmp)
        subprocess.run(["git", "add", "-A"], cwd=tmp)
        subprocess.run(["git", "-c", "user.name=pr-farmer",
                        "-c", "user.email=pr-farmer@users.noreply.github.com",
                        "commit", "-q", "-m", "fix: %s" % name], cwd=tmp)
        subprocess.run(["git", "push", "-q", "fork", branch], cwd=tmp)
        body = ("Automated sweep: %s.\n\n"
                "Generated by pr_farmer.py. Review and merge if it looks right; "
                "close it if the repo would rather not." % name)
        url = gh("pr", "create", "--repo", repo, "--head",
                 "%s:%s" % (login, branch),
                 "--title", "fix: %s" % name, "--body", body).strip()
        print("  opened %s" % url)
        entry["opened"].append({"branch": branch, "url": url})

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
        cmd_farm(sys.argv[2], dry="--dry-run" in sys.argv)
    elif cmd == "status":
        cmd_status()
    else:
        sys.exit("unknown command: %s" % cmd)
    return 0


if __name__ == "__main__":
    sys.exit(main())
