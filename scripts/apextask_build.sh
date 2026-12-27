#!/usr/bin/env bash
# Rebuild ad/APEXTASK from ad/GOAD with the approved rename map.
#
#   scripts/apextask_build.sh            (from anywhere; uses PYTHON or python)
#
# 1. copies ad/GOAD (minus README.md, which is GOAD spoiler documentation) into a
#    staging dir outside ad/, renames it there with scripts/rename_lab.py
#    (global map + per-user JSON pass on data/config.json; the engine's own
#    leftover scan and JSON check gate the step);
# 2. replaces the generated part of ad/APEXTASK with the staging output, keeping
#    the hand-written files listed in KEEP (and README.md if present, else a
#    generated placeholder is written);
# 3. runs the leftover scan over ad/APEXTASK (map keys + map allow_leftovers;
#    the mapping record files themselves are excluded) and the config
#    consistency check;
# 4. rebuilds the APEXTASK extension copies extensions/apextask-* from the
#    upstream extensions (scripts/apextask_build_extensions.sh: same engine and
#    map, staged, gated by leftover scan and the extension-aware consistency check).
# Re-runnable: every run rebuilds the generated files from ad/GOAD and extensions/.
# ad/GOAD and the upstream extensions are only read.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
PY="${PYTHON:-python}"
SRC_LAB="ad/GOAD"
LAB="ad/APEXTASK"
MAP="$LAB/rename-map.json"
# hand-written files inside $LAB that the build never overwrites or deletes
KEEP=("rename-map.json" "RENAME-MAP.md" "data/shared_role_vars.yml" "README.md")
# files of $SRC_LAB that do not belong in the new lab
DROP=("README.md")
# mapping record files hold every old name on purpose; not part of the leftover scan
SCAN_EXCLUDE=("rename-map.json" "RENAME-MAP.md")

winpath() { if command -v cygpath >/dev/null 2>&1; then cygpath -m "$1"; else printf '%s' "$1"; fi; }

[ -d "$SRC_LAB" ] || { echo "ERROR: $SRC_LAB not found" >&2; exit 2; }
[ -f "$MAP" ] || { echo "ERROR: $MAP not found" >&2; exit 2; }

STAGE="$(mktemp -d "${TMPDIR:-/tmp}/apextask-build.XXXXXX")"
trap 'rm -rf "$STAGE"' EXIT
echo "== staging in $STAGE"

# --- 1. copy + rename in staging ------------------------------------------
cp -R "$SRC_LAB/." "$STAGE/src"
for f in "${DROP[@]}"; do rm -f "$STAGE/src/$f"; done
"$PY" scripts/rename_lab.py --map "$MAP" --src "$(winpath "$STAGE/src")" --dst "$(winpath "$STAGE/out")"

for f in "${KEEP[@]}"; do
    if [ -e "$STAGE/out/$f" ]; then
        echo "ERROR: generated file $f collides with a hand-written file in $LAB" >&2
        exit 2
    fi
done

# --- 2. replace the generated part of ad/APEXTASK ------------------------
mkdir -p "$LAB"
keep_args=()
for f in "${KEEP[@]}"; do keep_args+=(! -path "$LAB/$f"); done
# delete every file that is not hand-written, then empty directories
find "$LAB" -type f "${keep_args[@]}" -delete
find "$LAB" -mindepth 1 -type d -empty -delete
cp -R "$STAGE/out/." "$LAB/"

if [ ! -e "$LAB/README.md" ]; then
    cat > "$LAB/README.md" <<'EOF'
# APEXTASK lab

This lab is generated. Do not edit the generated files by hand: change
`rename-map.json` (the old-to-new record, rendered as `RENAME-MAP.md`) and
rebuild with `scripts/apextask_build.sh`.

Placeholder: the full README (topology, deployment notes) is added in a later task.
EOF
fi

# --- 3. gates ---------------------------------------------------------------
ALLOW="$STAGE/scan-allow.txt"
printf '%s\n' "${SCAN_EXCLUDE[@]}" > "$ALLOW"
echo "== leftover scan of $LAB"
"$PY" scripts/rename_lab.py --map "$MAP" --scan "$LAB" --allow-file "$(winpath "$ALLOW")"
echo "== consistency check of $LAB"
"$PY" scripts/check_lab_consistency.py "$LAB"

# --- 4. extension copies (extensions/apextask-*) ---------------------------
bash scripts/apextask_build_extensions.sh
echo "== build OK"
