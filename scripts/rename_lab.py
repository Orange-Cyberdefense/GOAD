#!/usr/bin/env python3
"""Generic text-rewriting engine used to derive a renamed lab from GOAD.

apply_map      rewrite a string with an old->new mapping (longest key first,
               whole-token aware, case/escape/DN variants)
rename_tree    copy a tree, rewriting text files and file/dir names
scan_leftovers find remaining old keys in file contents, names and binaries
validate_json  check every .json file parses

CLI: rename_lab.py --map MAP --src SRC --dst DST [--allow-file FILE]
The map is YAML (needs PyYAML) or JSON. Exit status is non-zero on leftover
hits, invalid JSON in the output, or rename errors.
"""
from __future__ import annotations

import argparse
import fnmatch
import json
import os
import re
import shutil
import sys
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

DEFAULT_TEXT_EXTS = {
    "", ".json", ".ps1", ".psm1", ".psd1", ".tf", ".tfvars", ".yml", ".yaml", ".ini", ".cfg",
    ".html", ".htm", ".txt", ".md", ".conf", ".j2", ".sh", ".py", ".xml", ".csv", ".bat",
    ".cmd", ".inf", ".vbs", ".toml", ".pkr.hcl", ".hcl", ".sql", ".aspx", ".config", ".rb",
    ".pp", ".service", ".env", ".vars", ".tpl", ".ldif", ".reg",
}
SKIP_DIRS = {".git"}
_ALNUM = "A-Za-z0-9"
_DOTTED = re.compile(r"^[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)+$")


# --------------------------------------------------------------------------
# apply_map
# --------------------------------------------------------------------------
def _case_variants(old: str, new: str):
    """lower / UPPER / Capitalized variants for alphabetic (or lowercase dotted) keys."""
    out = []
    if old.isalpha():
        out.append((old.lower(), new.lower()))
        out.append((old.upper(), new.upper()))
        out.append((old[:1].upper() + old[1:].lower(), new[:1].upper() + new[1:]))
    elif _DOTTED.match(old) and old == old.lower():
        out.append((old.upper(), new.upper()))
    return out


def _expand(mapping):
    """Return dict variant_old -> new. Explicit entries always win over generated ones."""
    explicit: dict[str, str] = {}
    for old, new in mapping:
        if not old:
            raise ValueError("empty key in mapping")
        if old in explicit and explicit[old] != new:
            raise ValueError(f"conflicting mappings for {old!r}: {explicit[old]!r} / {new!r}")
        explicit[old] = new

    result = dict(explicit)

    def add(o, n):
        result.setdefault(o, n)

    pairs = list(explicit.items())
    for old, new in pairs:
        for o, n in _case_variants(old, new):
            add(o, n)
    # backslash escaping levels (plain, JSON, double JSON) and DN forms
    for old, new in list(result.items()):
        if "\\" in old:
            for level in (2, 4):
                add(old.replace("\\", "\\" * level), new.replace("\\", "\\" * level))
        if _DOTTED.match(old) and _DOTTED.match(new):
            ol, nl = old.split("."), new.split(".")
            for pfx in ("DC=", "dc="):
                add(",".join(pfx + p for p in ol), ",".join(pfx + p for p in nl))
    return result


def _boundary_alt(key: str) -> str:
    pre = f"(?<![{_ALNUM}])" if key[0].isascii() and key[0].isalnum() else ""
    post = f"(?![{_ALNUM}])" if key[-1].isascii() and key[-1].isalnum() else ""
    return f"{pre}{re.escape(key)}{post}"


@lru_cache(maxsize=32)
def _compile(mapping_t):
    table = _expand(mapping_t)
    keys = sorted(table, key=lambda k: (-len(k), k))
    rx = re.compile("|".join(_boundary_alt(k) for k in keys)) if keys else None
    return rx, table


def apply_map(text: str, mapping: list[tuple[str, str]]) -> str:
    rx, table = _compile(tuple((o, n) for o, n in mapping))
    if rx is None:
        return text
    return rx.sub(lambda m: table[m.group(0)], text)


# --------------------------------------------------------------------------
# rename_tree
# --------------------------------------------------------------------------
@dataclass
class Report:
    changed_files: list[Path] = field(default_factory=list)
    renamed_paths: list[tuple[Path, Path]] = field(default_factory=list)
    binary_files: list[Path] = field(default_factory=list)
    unprocessed_files: list[Path] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


@dataclass
class Hit:
    path: Path
    line_no: int  # 0 = path name or binary content
    key: str
    line: str


def _decode(data: bytes):
    if b"\x00" in data:
        return None
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return None


def rename_tree(src: Path, dst: Path, mapping, text_exts: set[str]) -> Report:
    src, dst = Path(src).resolve(), Path(dst).resolve()
    if dst == src or src in dst.parents or dst in src.parents:
        raise ValueError("dst must be separate from src (not equal, inside, or a parent)")
    if dst.exists():
        shutil.rmtree(dst)
    text_exts = {e.lower() for e in text_exts}
    rep = Report()
    seen: dict[str, Path] = {}

    for dirpath, dirnames, filenames in os.walk(src):
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS)
        rel_dir = Path(dirpath).relative_to(src)
        new_dir = dst.joinpath(*[apply_map(p, mapping) for p in rel_dir.parts])
        new_dir.mkdir(parents=True, exist_ok=True)
        if new_dir != dst / rel_dir:
            rep.renamed_paths.append((rel_dir, new_dir.relative_to(dst)))
        for name in sorted(filenames):
            rel = rel_dir / name
            new_name = apply_map(name, mapping)
            target = new_dir / new_name
            key = str(target.relative_to(dst)).lower()
            if key in seen:
                rep.errors.append(f"name collision: {seen[key]} and {rel} -> {target.relative_to(dst)}")
                continue
            seen[key] = rel
            if new_name != name:
                rep.renamed_paths.append((rel, target.relative_to(dst)))
            data = (Path(dirpath) / name).read_bytes()
            text = _decode(data)
            ext = Path(name).suffix.lower()
            if text is None:
                rep.binary_files.append(rel)
                target.write_bytes(data)
            elif ext in text_exts:
                new_text = apply_map(text, mapping)
                target.write_bytes(new_text.encode("utf-8"))
                if new_text != text:
                    rep.changed_files.append(rel)
            else:
                rep.unprocessed_files.append(rel)
                target.write_bytes(data)
    return rep


# --------------------------------------------------------------------------
# scan / validate
# --------------------------------------------------------------------------
def _iter_files(root: Path):
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS)
        for n in sorted(filenames):
            yield Path(dirpath) / n


def _allowed(rel: Path, line: str, allow: list[str]) -> bool:
    posix = rel.as_posix()
    return any(a and (a in line or fnmatch.fnmatch(posix, a)) for a in allow)


def scan_leftovers(root: Path, old_keys: list[str], allow: list[str]) -> list[Hit]:
    root = Path(root)
    keys = sorted({k for k in old_keys if k}, key=lambda k: (-len(k), k))
    if not keys:
        return []
    rx = re.compile("|".join(_boundary_alt(k) for k in keys), re.IGNORECASE)
    hits: list[Hit] = []

    def add(rel, n, m, line):
        if not _allowed(rel, line, allow):
            hits.append(Hit(rel, n, m.group(0), line))

    paths = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS)
        for n in dirnames + sorted(filenames):
            paths.append(Path(dirpath) / n)
    for p in sorted(paths):
        rel = p.relative_to(root)
        m = rx.search(rel.as_posix())
        if m:
            add(rel, 0, m, rel.as_posix())
    for p in _iter_files(root):
        rel = p.relative_to(root)
        data = p.read_bytes()
        text = _decode(data)
        if text is None:
            m = rx.search(data.decode("latin-1"))
            if m:
                add(rel, 0, m, "<binary>")
            continue
        for i, line in enumerate(text.splitlines(), 1):
            m = rx.search(line)
            if m:
                add(rel, i, m, line)
    return hits


def validate_json(root: Path) -> list[str]:
    errs = []
    for p in _iter_files(Path(root)):
        if p.suffix.lower() == ".json":
            try:
                json.loads(p.read_text(encoding="utf-8-sig"))
            except (ValueError, UnicodeDecodeError) as e:
                errs.append(f"{p.relative_to(root).as_posix()}: invalid JSON: {e}")
    return errs


# --------------------------------------------------------------------------
# map loading / CLI
# --------------------------------------------------------------------------
def load_map(path: Path) -> list[tuple[str, str]]:
    raw = Path(path).read_text(encoding="utf-8")
    if Path(path).suffix.lower() in (".yml", ".yaml"):
        try:
            import yaml
        except ImportError:
            raise SystemExit("PyYAML is required for a YAML map (or pass a .json map)")
        obj = yaml.safe_load(raw)
    else:
        obj = json.loads(raw)
    pairs: dict[str, str] = {}

    def put(o, n):
        if not isinstance(o, str) or not isinstance(n, str):
            return
        if o in pairs and pairs[o] != n:
            raise ValueError(f"conflicting mappings for {o!r}: {pairs[o]!r} / {n!r}")
        pairs[o] = n

    def walk(node):
        if isinstance(node, dict):
            for k, v in node.items():
                if isinstance(v, str):
                    put(k, v)
                elif isinstance(v, dict) and isinstance(v.get("new"), str):
                    if str(v.get("decision", v.get("action", ""))).lower() != "keep":
                        put(k, v["new"])
                else:
                    walk(v)
        elif isinstance(node, list):
            for item in node:
                if isinstance(item, dict):
                    o = item.get("old", item.get("key"))
                    if str(item.get("decision", item.get("action", ""))).lower() == "keep":
                        continue
                    put(o, item.get("new"))
                elif isinstance(item, (list, tuple)) and len(item) == 2:
                    put(item[0], item[1])

    walk(obj)
    return list(pairs.items())


def load_allow(path: Path | None) -> list[str]:
    if not path:
        return []
    return [l.rstrip("\r\n") for l in Path(path).read_text(encoding="utf-8").splitlines()
            if l.strip() and not l.lstrip().startswith("#")]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--map", required=True)
    ap.add_argument("--src", required=True)
    ap.add_argument("--dst", required=True)
    ap.add_argument("--allow-file")
    ap.add_argument("--text-ext", action="append", help="extra text extension (e.g. .foo)")
    a = ap.parse_args(argv)

    mapping = load_map(Path(a.map))
    exts = set(DEFAULT_TEXT_EXTS) | {e.lower() for e in (a.text_ext or [])}
    rep = rename_tree(Path(a.src), Path(a.dst), mapping, exts)
    print(f"rewritten text files: {len(rep.changed_files)}; renamed paths: {len(rep.renamed_paths)}")
    for label, items in (("BINARY (copied unchanged, review by hand)", rep.binary_files),
                         ("UNPROCESSED text-like (extension not in text set, copied unchanged)", rep.unprocessed_files)):
        if items:
            print(f"{label}:")
            for p in items:
                print(f"  {p.as_posix()}")
    rc = 0
    for e in rep.errors:
        print(f"ERROR: {e}")
        rc = 2
    jerrs = validate_json(Path(a.dst))
    for e in jerrs:
        print(f"ERROR: {e}")
        rc = rc or 1
    old_keys = [o for o, n in mapping if o != n]
    hits = scan_leftovers(Path(a.dst), old_keys, load_allow(a.allow_file))
    for h in hits:
        print(f"LEFTOVER {h.path.as_posix()}:{h.line_no}: [{h.key}] {h.line.strip()[:160]}")
        rc = rc or 1
    print("OK" if rc == 0 else f"FAILED (exit {rc})")
    return rc


if __name__ == "__main__":
    sys.exit(main())
