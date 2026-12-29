#!/bin/sh
# Build the merged project in a NEW folder, from the committed state of this branch. Changes
# nothing here, makes no commit and contacts no server.
#   sh backend/proposals/integration/try.sh FOLDER [--module-02]
# --module-02 includes the two fixes that Module 02's owner must approve.
set -eu
to=${1:?Give the path of a new folder}
[ ! -e "$to" ] || { echo "$to already exists"; exit 1; }
root=$(cd "$(dirname "$0")/../../.." && pwd)
git -C "$root" cat-file -e origin/feature/live-audio:backend/migrations/versions/0011_live_recording.py 2>/dev/null ||
  { echo "Your copy of feature/live-audio is old. Run: git fetch origin"; exit 1; }
git clone -q --no-hardlinks "$root" "$to"
cd "$to"
here=backend/proposals/integration
git fetch -q "$root" refs/remotes/origin/feature/live-audio:refs/heads/live-audio
git merge -q --no-commit --no-ff live-audio >/dev/null 2>&1 || true   # the expected conflicts
git diff --name-only --diff-filter=U | while read -r f; do git checkout -q --theirs "$f"; done
git apply "$here/1_merge_resolution.patch"
# Alerts keeps 0008. Sign-in (0009) then follows it instead of 0007.
versions=backend/migrations/versions
sed 's/^down_revision = "0007".*/down_revision = "0008"/' "$versions/0009_officer_sign_in.py" > next.tmp
mv next.tmp "$versions/0009_officer_sign_in.py"
cp backend/proposals/dashboard_access.py "$versions/0012_dashboard_access.py"
git apply "$here/2_alerts_sign_in.patch"
if [ "${2:-}" = --module-02 ]; then
  git apply "$here/4_sign_out_ends_feed.patch"
  git apply "$here/5_quiet_session_close.patch"
fi
cp "$here/adopt_alerts.py" backend/tools/
cp "$here/test_migration_paths.py" backend/tests/
if git grep -l '^<<<<<<< ' -- . ":!$here"; then echo "unresolved conflicts above"; exit 1; fi
echo "Built in $to"
