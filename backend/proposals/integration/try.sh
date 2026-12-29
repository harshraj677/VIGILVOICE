#!/bin/sh
# Build the merged project in a NEW folder, from the committed state of this branch and your
# copy of origin/main. Changes nothing here, makes no commit and contacts no server.
#   sh backend/proposals/integration/try.sh FOLDER [--with-proposals]
# --with-proposals adds migration 0012 and the two fixes that Module 02's owner must approve.
set -eu
to=${1:?Give the path of a new folder}
[ ! -e "$to" ] || { echo "$to already exists"; exit 1; }
root=$(cd "$(dirname "$0")/../../.." && pwd)
git -C "$root" cat-file -e origin/main:backend/migrations/versions/0011_live_recording.py 2>/dev/null ||
  { echo "Your copy of main is old. Run: git fetch origin"; exit 1; }
git clone -q --no-hardlinks "$root" "$to"
cd "$to"
here=backend/proposals/integration
git fetch -q "$root" refs/remotes/origin/main:refs/heads/their-main
git merge -q --no-commit --no-ff their-main >/dev/null 2>&1 || true   # the expected conflicts
git diff --name-only --diff-filter=U | while read -r f; do git checkout -q --theirs "$f"; done
git apply "$here/1_merge_resolution.patch"
# Alerts joins last, as CONTRIBUTING.md on main says.
alerts=backend/migrations/versions/0008_alerts.py
sed 's/^down_revision = "0007".*/down_revision = "0011"  # it joined after 0009 to 0011: see CONTRIBUTING.md/' "$alerts" > next.tmp
mv next.tmp "$alerts"
git apply "$here/2_alerts_sign_in.patch"
cp "$here/test_migration_paths.py" backend/tests/
if [ "${2:-}" = --with-proposals ]; then
  cp backend/proposals/dashboard_access.py backend/migrations/versions/0012_dashboard_access.py
  git apply "$here/4_sign_out_ends_feed.patch"
  git apply "$here/5_quiet_session_close.patch"
fi
if git grep -l '^<<<<<<< ' -- . ":!$here"; then echo "unresolved conflicts above"; exit 1; fi
echo "Built in $to"
