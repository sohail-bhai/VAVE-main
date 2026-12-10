#!/usr/bin/env bash
# Land a branch on main: fast-forward, then push.
#
# Why this exists: `git branch -f main <branch>` fails when main is checked
# out in another worktree ("cannot force update the branch used by worktree"),
# and a merge has to happen in that worktree instead. This script finds that
# worktree, fast-forwards main there, and pushes it, so one step works from
# any checkout.
#
# Usage:
#   scripts/land.sh <branch>            # fast-forward main to <branch> and push
#   scripts/land.sh <branch> --dry-run  # print the plan, change nothing
#
# Only fast-forwards. If the branch has diverged from main, this stops and
# says so; a real merge is a decision, not a script.
set -euo pipefail

branch="${1:-}"
flag="${2:-}"

if [ -z "$branch" ]; then
    echo "usage: scripts/land.sh <branch> [--dry-run]" >&2
    exit 2
fi
if [ "$flag" != "" ] && [ "$flag" != "--dry-run" ]; then
    echo "unknown option: $flag" >&2
    exit 2
fi

root="$(git rev-parse --show-toplevel)"
cd "$root"

if ! git rev-parse --verify --quiet "refs/heads/$branch" >/dev/null; then
    echo "no local branch named $branch" >&2
    exit 1
fi
if ! git rev-parse --verify --quiet refs/heads/main >/dev/null; then
    echo "this repository has no main branch" >&2
    exit 1
fi

git fetch --quiet origin || echo "warn: could not fetch origin; using local refs"

if ! git merge-base --is-ancestor main "$branch"; then
    echo "main is not an ancestor of $branch: the two have diverged." >&2
    echo "A real merge is needed; this script only fast-forwards." >&2
    exit 1
fi

if [ "$(git rev-parse main)" = "$(git rev-parse "$branch")" ]; then
    echo "main is already at $branch; nothing to move."
    exit 0
fi

# Find the worktree that has main checked out. A branch can only be updated
# through the worktree that holds it.
target=""
while IFS= read -r line; do
    case "$line" in
        "worktree "*) current="${line#worktree }" ;;
        "branch refs/heads/main") target="$current" ;;
    esac
done < <(git worktree list --porcelain)

if [ -z "$target" ]; then
    echo "main is checked out nowhere; run: git checkout main && git merge --ff-only $branch" >&2
    exit 1
fi

commits="$(git rev-list --count main.."$branch")"
short="$(git rev-parse --short "$branch")"
echo "plan: fast-forward main to $branch ($short, $commits commit(s)) in $target, then push origin main"
if [ "$flag" = "--dry-run" ]; then
    echo "dry run: nothing changed."
    exit 0
fi

git -C "$target" merge --ff-only "$branch"
git -C "$target" push origin main
echo "done: main is at $short and pushed."
