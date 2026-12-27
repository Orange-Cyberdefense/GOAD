#!/usr/bin/env bash
# Rebuild the APEXTASK extension copies (extensions/apextask-*) from the upstream
# extensions with the approved rename map. Called by scripts/apextask_build.sh;
# can also be run on its own once ad/APEXTASK exists.
#
# The copy list, the extension.json fields and the targeted line edits live in
# scripts/apextask_extensions.py. For each upstream extension:
# 1. copy it into a staging dir outside extensions/, verify the archives listed
#    in VERIFIED_ARCHIVES (byte-identical to upstream, unpacked content clean;
#    only then is the archive path allowed in the raw-byte leftover scan), and
#    rename it with scripts/rename_lab.py (same engine and map as the lab: global
#    map + per-user JSON pass on data/config.json; the engine's leftover scan and
#    JSON check gate the step);
# 2. apply the fixups (name = copy id, compatibility = ["APEXTASK"], description,
#    line edits) and gate on GOAD branding left, re-verify archives, rescan;
# 3. replace extensions/<copy id> (fully generated, no hand-written files) with
#    the staging output;
# 4. leftover scan of every copy (map keys + map allow_leftovers + verified
#    archives) and the lab consistency check with all copies merged in.
# The upstream extension dirs are only read.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
PY="${PYTHON:-python}"
LAB="ad/APEXTASK"
MAP="$LAB/rename-map.json"
EXT="extensions"
HELPER="scripts/apextask_extensions.py"

winpath() { if command -v cygpath >/dev/null 2>&1; then cygpath -m "$1"; else printf '%s' "$1"; fi; }

[ -f "$MAP" ] || { echo "ERROR: $MAP not found" >&2; exit 2; }
[ -f "$LAB/data/config.json" ] || { echo "ERROR: $LAB/data/config.json not found (build the lab first)" >&2; exit 2; }

PAIRS="$("$PY" "$HELPER" ids | tr -d '\r')"
srcs=(); dsts=()
while read -r s d; do
    [ -n "$s" ] || continue
    [[ "$d" =~ ^apextask-[a-z0-9-]+$ ]] || { echo "ERROR: refusing copy id '$d'" >&2; exit 2; }
    [ "$s" != "$d" ] || { echo "ERROR: copy id equals upstream id '$s'" >&2; exit 2; }
    [ -d "$EXT/$s" ] || { echo "ERROR: $EXT/$s not found" >&2; exit 2; }
    srcs+=("$s"); dsts+=("$d")
done <<< "$PAIRS"
[ "${#dsts[@]}" -gt 0 ] || { echo "ERROR: no extensions listed" >&2; exit 2; }

STAGE="$(mktemp -d "${TMPDIR:-/tmp}/apextask-ext-build.XXXXXX")"
trap 'rm -rf "$STAGE"' EXIT
echo "== staging extensions in $STAGE"
mkdir -p "$STAGE/src" "$STAGE/out" "$STAGE/allow"

# --- 1. copy, verify archives, rename -------------------------------------
for i in "${!srcs[@]}"; do
    cp -R "$EXT/${srcs[$i]}/." "$STAGE/src/${dsts[$i]}"
done
"$PY" "$HELPER" verify-archives --map "$MAP" --stage "$(winpath "$STAGE/src")" \
    --upstream "$(winpath "$ROOT/$EXT")" --allow-dir "$(winpath "$STAGE/allow")"
for d in "${dsts[@]}"; do
    echo "== rename $d"
    "$PY" scripts/rename_lab.py --map "$MAP" --src "$(winpath "$STAGE/src/$d")" \
        --dst "$(winpath "$STAGE/out/$d")" --allow-file "$(winpath "$STAGE/allow/$d.allow")"
done

# --- 2. fixups and staging gates ------------------------------------------
"$PY" "$HELPER" fixup "$(winpath "$STAGE/out")"
"$PY" "$HELPER" verify-archives --map "$MAP" --stage "$(winpath "$STAGE/out")" \
    --upstream "$(winpath "$ROOT/$EXT")" --allow-dir "$(winpath "$STAGE/allow")"
for d in "${dsts[@]}"; do
    "$PY" scripts/rename_lab.py --map "$MAP" --scan "$(winpath "$STAGE/out/$d")" \
        --allow-file "$(winpath "$STAGE/allow/$d.allow")" > "$STAGE/scan-$d.log" \
        || { cat "$STAGE/scan-$d.log"; echo "ERROR: staging scan of $d failed" >&2; exit 1; }
done

# --- 3. replace the copies ---------------------------------------------------
for d in "${dsts[@]}"; do
    rm -rf "${EXT:?}/${d:?}"
    cp -R "$STAGE/out/$d" "$EXT/$d"
done

# --- 4. gates on the final tree ---------------------------------------------
ext_args=()
for d in "${dsts[@]}"; do
    echo "== leftover scan of $EXT/$d"
    "$PY" scripts/rename_lab.py --map "$MAP" --scan "$EXT/$d" --allow-file "$(winpath "$STAGE/allow/$d.allow")"
    ext_args+=(--extension "$EXT/$d")
done
echo "== consistency check of $LAB with extensions ${dsts[*]}"
"$PY" scripts/check_lab_consistency.py "$LAB" "${ext_args[@]}"
echo "== extensions build OK"
