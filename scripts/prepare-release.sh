#!/usr/bin/env bash
# Prepare a matching source commit and annotated release tag. Never push or retag.
set -euo pipefail
cd "$(dirname "$0")/.."
tag=${1:?Usage: scripts/prepare-release.sh vMAJOR.MINOR.PATCH}
[[ $(git branch --show-current) == main ]] || { echo 'Run from main.' >&2; exit 1; }
git diff --quiet && git diff --cached --quiet || { echo 'Commit tracked changes first.' >&2; exit 1; }
git check-ref-format "refs/tags/$tag"
if git show-ref --verify --quiet "refs/tags/$tag"; then
    echo "Tag already exists: $tag" >&2
    exit 1
fi
python3 - "$tag" <<'PY'
import sys
from scripts.release_version import ROOT, project_version, version_from_tag

current = tuple(map(int, project_version(ROOT).split(".")))
target = tuple(map(int, version_from_tag(sys.argv[1]).split(".")))
if target < current:
    sys.exit("Refusing to downgrade main.")
PY
python3 scripts/release_version.py --set "$tag"
uv lock --check
python3 scripts/release_version.py --check "$tag"
files=(pyproject.toml uv.lock nightygo/_version.py web/version.js)
if ! git diff --quiet -- "${files[@]}"; then
    git commit -m "Prepare NightyGo $tag" -- "${files[@]}"
fi
git tag -a "$tag" -m "NightyGo $tag"
echo "Prepared locally. To publish: git push --atomic origin main refs/tags/$tag"
