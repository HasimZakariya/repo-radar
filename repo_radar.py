#!/usr/bin/env python3
"""repo-radar: scan a directory tree for git repos and show which ones need attention.

Zero dependencies — Python 3.8+ stdlib only.

Usage:
    repo_radar.py [PATH] [--depth N] [--fetch] [--json] [--all] [--sort FIELD]

Finds every git repository under PATH (default: current directory) and reports:
    * uncommitted changes (staged + unstaged)
    * untracked files
    * commits not pushed to upstream / commits behind upstream
    * branches with no upstream at all
    * stashes you probably forgot about
    * how long ago the last commit was
"""

import argparse
import concurrent.futures
import json
import os
import subprocess
import sys
import time

SKIP_DIRS = {
    "node_modules", ".venv", "venv", "env", "__pycache__", ".cache",
    ".cargo", ".rustup", ".npm", ".nvm", ".local", ".vscode", ".idea",
    "site-packages", "vendor", "dist", "build", ".tox", ".mypy_cache",
    "snap", ".steam", ".wine", ".gradle", ".m2",
}


def find_repos(root, max_depth):
    root = os.path.abspath(root)
    base_depth = root.rstrip(os.sep).count(os.sep)
    repos = []
    for dirpath, dirnames, _ in os.walk(root):
        depth = dirpath.rstrip(os.sep).count(os.sep) - base_depth
        if ".git" in dirnames or os.path.isfile(os.path.join(dirpath, ".git")):
            repos.append(dirpath)
            dirnames[:] = []  # don't descend into a repo (submodules belong to it)
            continue
        if depth >= max_depth:
            dirnames[:] = []
            continue
        dirnames[:] = [
            d for d in dirnames
            if d not in SKIP_DIRS and not (d.startswith(".") and d != ".")
        ]
    return sorted(repos)


def git(repo, *args, timeout=20):
    try:
        out = subprocess.run(
            ["git", "-C", repo, *args],
            capture_output=True, text=True, timeout=timeout,
        )
        return out.stdout.strip() if out.returncode == 0 else None
    except (subprocess.TimeoutExpired, OSError):
        return None


def humanize_age(seconds):
    if seconds < 0:
        return "future?"
    for limit, unit in ((60, "s"), (3600, "m"), (86400, "h"), (86400 * 30, "d")):
        if seconds < limit:
            prev = {"s": 1, "m": 60, "h": 3600, "d": 86400}[unit]
            return f"{int(seconds // prev)}{unit}"
    if seconds < 86400 * 365:
        return f"{int(seconds // (86400 * 30))}mo"
    return f"{seconds / (86400 * 365):.1f}y"


def inspect_repo(repo, do_fetch, now):
    info = {
        "path": repo, "branch": None, "dirty": 0, "untracked": 0,
        "ahead": 0, "behind": 0, "upstream": True, "stashes": 0,
        "last_commit_age": None, "error": None,
    }
    if do_fetch:
        git(repo, "fetch", "--quiet", timeout=60)

    status = git(repo, "status", "--porcelain")
    if status is None:
        info["error"] = "git status failed"
        return info
    for line in status.splitlines():
        if line.startswith("??"):
            info["untracked"] += 1
        else:
            info["dirty"] += 1

    info["branch"] = git(repo, "rev-parse", "--abbrev-ref", "HEAD") or "?"

    counts = git(repo, "rev-list", "--left-right", "--count", "@{upstream}...HEAD")
    if counts is None:
        info["upstream"] = False
    else:
        behind, ahead = counts.split()
        info["behind"], info["ahead"] = int(behind), int(ahead)

    stashes = git(repo, "stash", "list")
    info["stashes"] = len(stashes.splitlines()) if stashes else 0

    ts = git(repo, "log", "-1", "--format=%ct")
    if ts and ts.isdigit():
        info["last_commit_age"] = now - int(ts)

    info["needs_attention"] = bool(
        info["dirty"] or info["untracked"] or info["ahead"]
        or info["behind"] or info["stashes"] or not info["upstream"]
    )
    return info


class Color:
    def __init__(self, enabled):
        self.enabled = enabled

    def paint(self, text, code):
        return f"\033[{code}m{text}\033[0m" if self.enabled else text

    def red(self, t):    return self.paint(t, "31")
    def green(self, t):  return self.paint(t, "32")
    def yellow(self, t): return self.paint(t, "33")
    def cyan(self, t):   return self.paint(t, "36")
    def dim(self, t):    return self.paint(t, "2")
    def bold(self, t):   return self.paint(t, "1")


def render_table(repos, root, c, show_all):
    shown = [r for r in repos if show_all or r["needs_attention"] or r["error"]]
    if not shown:
        return ""

    rows = []
    for r in shown:
        rel = os.path.relpath(r["path"], root)
        if r["error"]:
            rows.append((rel, c.red(r["error"]), "", "", ""))
            continue
        flags = []
        if r["dirty"]:
            flags.append(c.red(f"±{r['dirty']}"))
        if r["untracked"]:
            flags.append(c.yellow(f"?{r['untracked']}"))
        if r["ahead"]:
            flags.append(c.cyan(f"↑{r['ahead']}"))
        if r["behind"]:
            flags.append(c.cyan(f"↓{r['behind']}"))
        if r["stashes"]:
            flags.append(c.yellow(f"⚑{r['stashes']}"))
        if not r["upstream"]:
            flags.append(c.dim("no-upstream"))
        state = " ".join(flags) if flags else c.green("clean")
        age = humanize_age(r["last_commit_age"]) if r["last_commit_age"] is not None else "-"
        rows.append((rel, r["branch"], state, age, ""))

    def visible_len(s):
        out, skip = 0, False
        for ch in s:
            if ch == "\033":
                skip = True
            elif skip and ch == "m":
                skip = False
            elif not skip:
                out += 1
        return out

    headers = ("REPO", "BRANCH", "STATE", "LAST COMMIT", "")
    widths = [max(visible_len(row[i]) for row in rows + [headers]) for i in range(4)]
    lines = ["  ".join(h.ljust(widths[i]) for i, h in enumerate(headers[:4])).rstrip()]
    for row in rows:
        lines.append("  ".join(
            cell + " " * (widths[i] - visible_len(cell)) for i, cell in enumerate(row[:4])
        ).rstrip())
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser(
        prog="repo-radar",
        description="Scan a directory tree for git repos that need attention.",
    )
    ap.add_argument("path", nargs="?", default=".", help="root directory to scan (default: .)")
    ap.add_argument("--depth", type=int, default=3, help="max directory depth to search (default: 3)")
    ap.add_argument("--fetch", action="store_true", help="run 'git fetch' in each repo first (slower)")
    ap.add_argument("--json", action="store_true", help="machine-readable JSON output")
    ap.add_argument("--all", action="store_true", help="also show clean repos")
    ap.add_argument("--sort", choices=["path", "age", "dirty"], default="path",
                    help="sort order (default: path)")
    ap.add_argument("--jobs", type=int, default=8, help="parallel workers (default: 8)")
    args = ap.parse_args()

    root = os.path.abspath(args.path)
    if not os.path.isdir(root):
        print(f"repo-radar: not a directory: {root}", file=sys.stderr)
        return 2

    repo_paths = find_repos(root, args.depth)
    if not repo_paths:
        print(f"No git repositories found under {root} (depth {args.depth}).")
        return 0

    now = int(time.time())
    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, args.jobs)) as pool:
        repos = list(pool.map(lambda p: inspect_repo(p, args.fetch, now), repo_paths))

    if args.sort == "age":
        repos.sort(key=lambda r: r["last_commit_age"] if r["last_commit_age"] is not None else -1)
    elif args.sort == "dirty":
        repos.sort(key=lambda r: -(r["dirty"] + r["untracked"] + r["ahead"]))

    if args.json:
        print(json.dumps(repos, indent=2, ensure_ascii=False))
        return 0

    c = Color(sys.stdout.isatty())
    table = render_table(repos, root, c, args.all)
    attention = sum(1 for r in repos if r["needs_attention"])
    clean = len(repos) - attention

    if table:
        print(table)
        print()
    legend = c.dim("±changed  ?untracked  ↑unpushed  ↓behind  ⚑stashed")
    summary = (
        f"{c.bold(str(len(repos)))} repos: "
        f"{c.red(str(attention)) if attention else '0'} need attention, "
        f"{c.green(str(clean))} clean"
    )
    if not args.all and clean and not attention:
        summary += c.dim("  (use --all to list them)")
    print(summary)
    print(legend)
    return 1 if attention else 0


if __name__ == "__main__":
    sys.exit(main())
