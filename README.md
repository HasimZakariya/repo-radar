# repo-radar

One-file CLI that scans a directory tree for git repositories and shows which ones need attention: uncommitted changes, untracked files, unpushed commits, branches behind remote, forgotten stashes, and missing upstreams.

No dependencies — Python 3.8+ stdlib only.

## Install

```bash
curl -o ~/bin/repo-radar https://raw.githubusercontent.com/HasimZakariya/repo-radar/main/repo_radar.py
chmod +x ~/bin/repo-radar
```

Or just copy `repo_radar.py` anywhere on your `PATH`.

## Usage

```bash
repo-radar ~              # scan your home directory (depth 3 by default)
repo-radar ~ --all        # also list clean repos
repo-radar ~ --fetch      # git fetch each repo first, so ↓behind is accurate
repo-radar ~ --sort age   # most recently touched first
repo-radar ~ --json       # machine-readable output for scripts
```

Example output:

```
REPO                          BRANCH  STATE              LAST COMMIT
rocketchat-export             main    ±4 ?1 no-upstream  2h
factory-os                    main    ?1                 4d
github_repos/prop-crm         main    ?2                 4mo

18 repos: 5 need attention, 13 clean
±changed  ?untracked  ↑unpushed  ↓behind  ⚑stashed
```

## Legend

| Symbol | Meaning |
|---|---|
| `±N` | N modified/staged files |
| `?N` | N untracked files |
| `↑N` | N commits not pushed to upstream |
| `↓N` | N commits behind upstream |
| `⚑N` | N stashes |
| `no-upstream` | branch has no remote tracking branch |

## Notes

- Exit code is `1` when any repo needs attention, `0` when everything is clean — handy for shell prompts and CI.
- Skips heavy directories (`node_modules`, `.venv`, `.cache`, …) and does not descend into repos, so it is fast even on a large home directory.
- `↓behind` is only as fresh as your last fetch; use `--fetch` when you need it accurate.
- Repos are inspected in parallel (`--jobs`, default 8).
