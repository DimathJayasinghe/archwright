#!/usr/bin/env bash
# Build dist/archwright-<version>.zip containing only the skill folder, after validating it.
# Usage: bash tools/build_release.sh v0.1.0
set -euo pipefail
VERSION="${1:?usage: bash tools/build_release.sh vX.Y.Z}"
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
SKILL_VERSION="$(sed -n 's/^  version: "\(.*\)"$/\1/p' skills/archwright/SKILL.md)"
if [ "v$SKILL_VERSION" != "$VERSION" ]; then
  echo "SKILL.md metadata.version is '$SKILL_VERSION'; set it to '${VERSION#v}' before releasing $VERSION" >&2
  exit 1
fi
python3 tools/validate_skill.py skills/archwright
python3 -m unittest discover -s tools/tests >/dev/null 2>&1 || { echo "tests failed" >&2; exit 1; }
mkdir -p dist
OUT="dist/archwright-$VERSION.zip"
rm -f "$OUT"
(cd skills && python3 - "$ROOT/$OUT" "$ROOT/LICENSE" <<'PY'
import os, sys, zipfile
with zipfile.ZipFile(sys.argv[1], "w", zipfile.ZIP_DEFLATED) as z:
    for folder, dirs, files in os.walk("archwright"):
        dirs[:] = sorted(d for d in dirs if d != "__pycache__")
        for name in sorted(files):
            if not name.endswith(".pyc"):
                z.write(os.path.join(folder, name))
    z.write(sys.argv[2], "archwright/LICENSE")  # MIT: copies carry the notice
PY
)
echo "built $OUT"
