#!/bin/zsh
# Builds main's iPhone app on the Mac and installs it on the owner's phone, in a throwaway worktree of
# the Mac's checkout that is removed afterwards with its build folder. The Pi's autodeploy runs it
# over ssh (`ssh trenton-mac 'zsh -s' < mac-install-main.sh`) whenever clients/ios moves on main;
# signing needs the logged-in session, so the build runs through scripts/gui-run.sh.
set -euo pipefail
export PATH=/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin
REPO=$HOME/Development/GitHub/AI/Sunday
git -C "$REPO" fetch -q origin main
WT=$(mktemp -d /tmp/sunday-ios.XXXXXX)/w
trap 'git -C "$REPO" worktree remove --force "$WT" 2>/dev/null; rm -rf "$(dirname "$WT")"' EXIT
git -C "$REPO" worktree add -q --detach "$WT" origin/main
cd "$WT/clients/ios"
echo "building main $(git rev-parse --short HEAD)"
scripts/gui-run.sh scripts/install.sh
