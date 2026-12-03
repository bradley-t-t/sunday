#!/bin/zsh
# The Pi's autodeploy pipes this over SSH to the Mac when clients/ios changes on main. It builds in a
# throwaway worktree, deleted afterward, through scripts/gui-run.sh because signing needs the GUI session.
set -euo pipefail
export PATH=/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin
REPO=$HOME/Development/GitHub/AI/sunday
git -C "$REPO" fetch -q origin main
WT=$(mktemp -d /tmp/sunday-ios.XXXXXX)/w
trap 'git -C "$REPO" worktree remove --force "$WT" 2>/dev/null; rm -rf "$(dirname "$WT")"' EXIT
git -C "$REPO" worktree add -q --detach "$WT" origin/main
cd "$WT/clients/ios"
echo "building main $(git rev-parse --short HEAD)"
scripts/gui-run.sh scripts/install.sh
