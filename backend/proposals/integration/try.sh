#!/bin/sh
# Build the merged backend in a NEW folder, from this working copy. Changes nothing here,
# makes no commit and contacts no server.   sh backend/proposals/integration/try.sh FOLDER
# Add --module-02 after FOLDER to include the three fixes that Module 02's owner must approve.
set -eu
to=${1:?Give the path of a new folder}
[ ! -e "$to" ] || { echo "$to already exists"; exit 1; }
root=$(cd "$(dirname "$0")/../../.." && pwd)
here=$root/backend/proposals/integration
git clone -q --no-hardlinks "$root" "$to"
cd "$to"
to=$(pwd)
git -C "$root" cat-file -e origin/feature/recorded-audio:backend/migrations/versions/0009_officer_sign_in.py 2>/dev/null ||
  { echo "Your copy of feature/recorded-audio is old. Run: git fetch origin"; exit 1; }
git fetch -q "$root" refs/remotes/origin/feature/recorded-audio:refs/heads/recorded-audio
git merge -q --no-commit --no-ff recorded-audio >/dev/null 2>&1 || true   # the expected conflicts

# The backend work that is not committed yet. api.py and auth.py are in the resolution.
(cd "$root" && { git ls-files -o --exclude-standard backend; git diff --name-only HEAD -- backend; }) |
  while read -r f; do
    case $f in
      backend/proposals/*|backend/vigilvoice/api.py|backend/vigilvoice/auth.py) ;;
      *) git diff --quiet HEAD recorded-audio -- "$f" || echo "note: also changed by the other branch: $f"
         mkdir -p "$(dirname "$f")" && cp "$root/$f" "$f" ;;
    esac
  done

git checkout -q --theirs backend/vigilvoice/api.py backend/vigilvoice/auth.py backend/tests/conftest.py
git apply "$here/1_merge_resolution.patch"
# Alerts keeps 0008. Sign-in (0009) then follows it instead of 0007.
versions=backend/migrations/versions
sed 's/^down_revision = "0007".*/down_revision = "0008"/' "$versions/0009_officer_sign_in.py" > next.tmp
mv next.tmp "$versions/0009_officer_sign_in.py"
cp "$root/backend/proposals/dashboard_access.py" "$versions/0011_dashboard_access.py"
git apply "$here/2_alerts_sign_in.patch"
if [ "${2:-}" = --module-02 ]; then
  git apply "$here/3_live_startup_race.patch"
  git apply "$here/4_sign_out_ends_feed.patch"
  git apply "$here/5_quiet_session_close.patch"
fi
cp "$here/adopt_alerts.py" backend/tools/
cp "$here/test_migration_paths.py" backend/tests/
if grep -rl '^<<<<<<<' backend; then echo "unresolved conflicts above"; exit 1; fi
echo "Built in $to. The root documents still have merge conflicts to settle by hand."
