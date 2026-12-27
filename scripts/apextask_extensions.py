#!/usr/bin/env python3
"""APEXTASK extension copies: the list, targeted fixups and gates.

The copies themselves are produced by scripts/rename_lab.py with the lab map
(see scripts/apextask_build_extensions.sh). This module holds what the map
cannot express and checks the result:

  EXTENSIONS          upstream extension dir -> APEXTASK copy dir (= goad extension id)
  fix_extension_json  name = copy id, compatibility = ["APEXTASK"], description override
  LINE_EDITS          exact whole-line edits (each old line must occur exactly once)
  VERIFIED_ARCHIVES   binaries whose raw-byte scan gives false hits; allowed only
                      when byte-identical to upstream and their unpacked content
                      scans clean
  branding_leftovers  remaining "GOAD" tokens outside documented upstream credits

CLI:
  apextask_extensions.py ids
  apextask_extensions.py fixup STAGE_DIR
  apextask_extensions.py verify-archives --map MAP --stage STAGE_DIR --upstream EXT_ROOT --allow-dir DIR
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import tempfile
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import rename_lab  # noqa: E402

EXTENSIONS = {
    "ws01": "apextask-ws1",
    "exchange": "apextask-exchange",
    "lx01": "apextask-lx01",
    "elk": "apextask-elk",
    "wazuh": "apextask-wazuh",
    "guacamole": "apextask-guacamole",
}
COMPATIBILITY = ["APEXTASK"]
# only where the upstream description carries GOAD branding
DESCRIPTIONS = {
    "apextask-exchange": "Add an Exchange server to the APEXTASK lab",
}


def _readme_generic(src: str, dst: str):
    return [
        (f"- Extension Name: {src}", f"- Extension Name: {dst}"),
        ("- Compatible with labs : *", "- Compatible with labs : APEXTASK"),
        (f"instance_id> install_extension {src}", f"instance_id> install_extension {dst}"),
    ]


# dst id -> {relative path: [(old whole line, new line or None to delete)]}
LINE_EDITS = {
    "apextask-ws1": {
        "README.md": [
            ("- Extension Name: ws01", "- Extension Name: apextask-ws1"),
            ("- Description: Add a Windows 10 workstation to the lab GOAD or GOAD Light in the domain apextask.net",
             "- Description: Add a Windows 10 workstation to the APEXTASK lab in the domain apextask.net"),
            ("  - GOAD", "  - APEXTASK"),
            ("  - GOAD-Light", None),
            ("instance_id> install_extension ws01", "instance_id> install_extension apextask-ws1"),
        ],
    },
    "apextask-exchange": {
        "README.md": [("- name: exchange", "- name: apextask-exchange")],
    },
    "apextask-lx01": {
        "providers/proxmox/linux.tf": [('  desc               = "lx01 GOAD"',
                                        '  desc               = "lx01 APEXTASK"')],
    },
    "apextask-elk": {"README.md": _readme_generic("elk", "apextask-elk")},
    "apextask-wazuh": {"README.md": _readme_generic("wazuh", "apextask-wazuh")},
    "apextask-guacamole": {
        "README.md": _readme_generic("guacamole", "apextask-guacamole"),
        "providers/proxmox/linux.tf": [('  desc               = "guacamole GOAD"',
                                        '  desc               = "guacamole APEXTASK"')],
        # the playbook merges the sibling extensions' data/config.json by directory name
        "ansible/install.yml": [
            ("        - exchange", "        - apextask-exchange"),
            ("        - lx01", "        - apextask-lx01"),
            ("        - ws01", "        - apextask-ws1"),
        ],
    },
}
# dst id -> archives (relative paths) copied unchanged from upstream
VERIFIED_ARCHIVES = {
    "apextask-elk": ["ansible/roles/logs_windows/files/Sysmon.zip"],
}
# "GOAD" kept on purpose: links crediting upstream GOAD pull requests
BRANDING_ALLOW = ["github.com/Orange-Cyberdefense/GOAD/"]
_GOAD = re.compile(r"(?<![A-Za-z0-9])goad(?![A-Za-z0-9])", re.I)


class FixupError(Exception):
    pass


def apply_line_edits(path: Path, edits):
    """Replace (or delete, new=None) whole lines; each old line must occur exactly once.

    Lines are compared without their line ending, which is preserved.
    """
    data = path.read_bytes()
    dec = rename_lab._decode_ex(data)
    if dec is None:
        raise FixupError(f"{path}: not a text file")
    text, enc = dec
    lines = text.splitlines(keepends=True)
    for old, new in edits:
        idx = [i for i, l in enumerate(lines) if l.rstrip("\r\n") == old]
        if len(idx) != 1:
            raise FixupError(f"{path}: expected line {old!r} exactly once, found {len(idx)}")
        i = idx[0]
        eol = lines[i][len(old):]
        if new is None:
            del lines[i]
        else:
            lines[i] = new + eol
    path.write_bytes(rename_lab._encode("".join(lines), enc))


def fix_extension_json(ext_dir: Path, ext_id: str, description: str | None):
    p = Path(ext_dir) / "extension.json"
    obj = json.loads(p.read_text(encoding="utf-8-sig"))
    obj["name"] = ext_id
    obj["compatibility"] = list(COMPATIBILITY)
    if description is not None:
        obj["description"] = description
    if _GOAD.search(obj.get("description", "")):
        raise FixupError(f"{p}: description still carries GOAD branding: {obj['description']!r}")
    p.write_text(json.dumps(obj, indent=4) + "\n", encoding="utf-8")


def branding_leftovers(root: Path) -> list[str]:
    out = []
    for p in sorted(Path(root).rglob("*")):
        if not p.is_file():
            continue
        text = rename_lab._decode(p.read_bytes())
        if text is None:
            continue
        for n, line in enumerate(text.splitlines(), 1):
            if _GOAD.search(line) and not any(a in line for a in BRANDING_ALLOW):
                out.append(f"{p.relative_to(root).as_posix()}:{n}: {line.strip()[:160]}")
    return out


def fixup(stage: Path) -> list[str]:
    errs = []
    for ext_id in EXTENSIONS.values():
        d = Path(stage) / ext_id
        if not d.is_dir():
            errs.append(f"{ext_id}: not found in {stage}")
            continue
        try:
            fix_extension_json(d, ext_id, DESCRIPTIONS.get(ext_id))
            for rel, edits in LINE_EDITS.get(ext_id, {}).items():
                apply_line_edits(d / rel, edits)
        except (FixupError, OSError, ValueError) as e:
            errs.append(f"{ext_id}: {e}")
            continue
        errs += [f"{ext_id}: GOAD branding left: {h}" for h in branding_leftovers(d)]
    return errs


def verify_archive(copy: Path, upstream: Path, old_keys, workdir: Path) -> list[str]:
    """Allowed only if byte-identical to upstream and the unpacked content scans clean."""
    if Path(copy).read_bytes() != Path(upstream).read_bytes():
        return [f"{copy}: differs from upstream {upstream}"]
    workdir = Path(workdir)
    workdir.mkdir(parents=True, exist_ok=True)
    try:
        with zipfile.ZipFile(copy) as z:
            z.extractall(workdir)
    except zipfile.BadZipFile as e:
        return [f"{copy}: cannot unpack: {e}"]
    return [f"{copy}: unpacked {h.path.as_posix()}:{h.line_no}: [{h.key}]"
            for h in rename_lab.scan_leftovers(workdir, old_keys, [])]


def _verify_main(a) -> int:
    old_keys = [o for o, n in rename_lab.load_map(Path(a.map)) if o != n]
    allow_dir = Path(a.allow_dir)
    allow_dir.mkdir(parents=True, exist_ok=True)
    rc = 0
    src_of = {v: k for k, v in EXTENSIONS.items()}
    for ext_id in EXTENSIONS.values():
        lines = []
        for rel in VERIFIED_ARCHIVES.get(ext_id, []):
            with tempfile.TemporaryDirectory() as tmp:
                errs = verify_archive(Path(a.stage) / ext_id / rel, Path(a.upstream) / src_of[ext_id] / rel,
                                      old_keys, Path(tmp) / "x")
            for e in errs:
                print(f"ERROR: {e}")
                rc = 1
            if not errs:
                print(f"verified archive {ext_id}/{rel}: identical to upstream, unpacked content clean")
                lines.append(rel)
        (allow_dir / f"{ext_id}.allow").write_text("".join(l + "\n" for l in lines), encoding="utf-8")
    return rc


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("ids", help="print 'upstream copy' pairs")
    f = sub.add_parser("fixup", help="apply extension.json and line fixups in STAGE_DIR/<copy id>")
    f.add_argument("stage")
    v = sub.add_parser("verify-archives", help="verify VERIFIED_ARCHIVES, write <copy id>.allow files")
    v.add_argument("--map", required=True)
    v.add_argument("--stage", required=True)
    v.add_argument("--upstream", required=True)
    v.add_argument("--allow-dir", required=True)
    a = ap.parse_args(argv)
    if a.cmd == "ids":
        for s, d in EXTENSIONS.items():
            print(f"{s} {d}")
        return 0
    if a.cmd == "fixup":
        errs = fixup(Path(a.stage))
        for e in errs:
            print(f"ERROR: {e}")
        print("fixup OK" if not errs else f"fixup FAILED: {len(errs)} error(s)")
        return 1 if errs else 0
    return _verify_main(a)


if __name__ == "__main__":
    sys.exit(main())
