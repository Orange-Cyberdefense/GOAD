#!/usr/bin/env python3
"""Generic text-rewriting engine used to derive a renamed lab from GOAD.

apply_map      rewrite a string with an old->new mapping (longest key first,
               whole-token aware, case/escape/DN variants)
rename_tree    copy a tree, rewriting text files and file/dir names
scan_leftovers find remaining old keys in file contents, names and binaries
validate_json  check every .json file parses

CLI: rename_lab.py --map MAP --src SRC --dst DST [--allow-file FILE] [--force]
     rename_lab.py --map MAP --scan ROOT [--allow-file FILE]   (scan only, lists uninspected files)
The map is a strict-schema JSON (or YAML with PyYAML) file; see load_map_full. Exit status is non-zero on leftover
hits, invalid JSON in the output, or rename errors.
"""
from __future__ import annotations

import argparse
import fnmatch
import json
import os
import re
import sys
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

DEFAULT_TEXT_EXTS = {
    "", ".json", ".ps1", ".psm1", ".psd1", ".tf", ".tfvars", ".yml", ".yaml", ".ini", ".cfg",
    ".html", ".htm", ".txt", ".md", ".conf", ".j2", ".sh", ".py", ".xml", ".csv", ".bat",
    ".cmd", ".inf", ".vbs", ".toml", ".hcl", ".sql", ".aspx", ".config", ".rb",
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


_BOMS = ((b"\xff\xfe", "utf-16-le"), (b"\xfe\xff", "utf-16-be"))


def _decode_ex(data: bytes):
    """Return (text, encoding) or None for binary. UTF-16 with BOM is text."""
    for bom, enc in _BOMS:
        if data.startswith(bom) and not data.startswith(b"\xff\xfe\x00\x00"):
            try:
                return data[2:].decode(enc), enc
            except UnicodeDecodeError:
                return None
    if b"\x00" in data:
        return None
    try:
        return data.decode("utf-8"), "utf-8"
    except UnicodeDecodeError:
        return None


def _decode(data: bytes):
    r = _decode_ex(data)
    return None if r is None else r[0]


def _encode(text: str, enc: str) -> bytes:
    if enc == "utf-8":
        return text.encode("utf-8")
    bom = {e: b for b, e in _BOMS}[enc]
    return bom + text.encode(enc)


# --------------------------------------------------------------------------
# JSON-aware per-user pass
# --------------------------------------------------------------------------
_SAM_FIELDS = {"samaccountname", "username", "user_name", "sam", "login", "user"}
_NAME_FIELDS = {"description", "displayname", "display_name", "name", "fullname", "full_name", "cn"}


_NAME_WORD = re.compile(r"^[A-Za-z][A-Za-z'-]*$")


def _is_name_only(value: str, givens, surnames, sams) -> bool:
    """True when value is just this person's name, possibly misspelled.

    Accepts the bare given name / sAMAccountName, or two name-like words where
    the first is a known given name or the second a known surname (so
    "Darnerys Targaryen" and "Robert Lanister" count, "Brainless Giant" not).
    """
    v = value.strip().lower()
    if v in givens or v in sams:
        return True
    words = v.split()
    return (len(words) == 2 and all(_NAME_WORD.match(w) for w in words)
            and (words[0] in givens or words[1] in surnames))


def _rewrite_one_user(rec: dict, u: dict) -> dict:
    old_given = rec.get("firstname", u["old_given"])
    old_sn = rec.get("surname", u["old_surname"])
    new_full = f"{u['new_given']} {u['new_surname']}"
    givens = {x.lower() for x in (old_given, u["old_given"]) if isinstance(x, str) and x not in ("", "-")}
    surnames = {x.lower() for x in (old_sn, u["old_surname"]) if isinstance(x, str) and x not in ("", "-")}
    sams = {u["old"].lower()}
    pairs = []
    if isinstance(old_given, str) and isinstance(old_sn, str):
        pairs.append((f"{old_given} {old_sn}", f"{u['new_given']} {u['new_surname']}"))
    pairs.append((u["old_surname"], u["new_surname"]))
    if isinstance(old_sn, str) and old_sn != u["old_surname"]:
        pairs.append((old_sn, u["new_surname"]))
    pairs.append((u["old_given"], u["new_given"]))
    pairs = sorted({p for p in pairs if p[0]}, key=lambda p: -len(p[0]))
    out = {}
    for k, v in rec.items():
        kl = k.lower()
        if k == "firstname":
            v = u["new_given"]
        elif k == "surname":
            v = u["new_surname"]
        elif kl in _SAM_FIELDS and isinstance(v, str) and v.lower() == u["old"].lower():
            v = u["new"]
        elif kl in _NAME_FIELDS and isinstance(v, str):
            if _is_name_only(v, givens, surnames, sams):
                v = new_full
            else:
                for o, n in pairs:
                    v = re.sub(f"(?<![{_ALNUM}]){re.escape(o)}(?![{_ALNUM}])", lambda m, n=n: n, v,
                               flags=re.IGNORECASE)
        out[k] = v
    return out


def rewrite_user_records(obj, users: list[dict]):
    """Rewrite every `users` mapping in a parsed lab config, per user record.

    Matches records by their (old) sAMAccountName key, renames the key, and sets
    firstname/surname/sam-like/description/display fields from the user entry, so
    a shared or misspelled surname is mapped per user rather than per token.
    """
    by_old = {u["old"].lower(): u for u in users}

    def walk(node):
        if isinstance(node, dict):
            res = {}
            for k, v in node.items():
                if k == "users" and isinstance(v, dict):
                    ud = {}
                    for sam, rec in v.items():
                        u = by_old.get(sam.lower()) if isinstance(rec, dict) else None
                        if u:
                            ud[u["new"]] = walk(_rewrite_one_user(rec, u))
                        else:
                            ud[sam] = walk(rec)
                    res[k] = ud
                else:
                    res[k] = walk(v)
            return res
        if isinstance(node, list):
            return [walk(x) for x in node]
        return node

    return walk(obj)


def _rewrite_config_text(text: str, users: list[dict]) -> str:
    stripped = text.lstrip("﻿")
    bom = text[: len(text) - len(stripped)]
    try:
        obj = json.loads(stripped)
    except ValueError:
        return text  # invalid JSON is reported later by validate_json
    new = rewrite_user_records(obj, users)
    if new == obj:
        return text
    m = re.search(r"^( +|\t+)\S", stripped, re.M)
    indent = m.group(1) if m else None
    nl = "\r\n" if "\r\n" in stripped else "\n"
    out = json.dumps(new, indent=indent, ensure_ascii=False)
    if nl != "\n":
        out = out.replace("\n", nl)
    if stripped.endswith("\n"):
        out += nl
    return bom + out


def _is_user_config(rel: Path, extra: set) -> bool:
    return rel.as_posix() in extra or (rel.name == "config.json" and "data" in rel.parent.parts)


def rename_tree(src: Path, dst: Path, mapping, text_exts: set[str], users=None,
                user_config_files=()) -> Report:
    """Copy src into dst (never deleting anything already in dst) with rewrites.

    users: user entries (see load_map_full); when given, lab data/config.json
    files (and any path in user_config_files, relative to src, posix) get the
    JSON-aware per-user pass before the global map is applied.
    """
    src, dst = Path(src).resolve(), Path(dst).resolve()
    if dst == src or src in dst.parents or dst in src.parents:
        raise ValueError("dst must be separate from src (not equal, inside, or a parent)")
    extra_cfg = {Path(p).as_posix() for p in user_config_files}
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
            dec = _decode_ex(data)
            text, enc = dec if dec else (None, None)
            ext = Path(name).suffix.lower()
            if text is None:
                rep.binary_files.append(rel)
                target.write_bytes(data)
            elif ext in text_exts:
                new_text = text
                if users and _is_user_config(rel, extra_cfg):
                    new_text = _rewrite_config_text(new_text, users)
                new_text = apply_map(new_text, mapping)
                target.write_bytes(_encode(new_text, enc))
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
            # raw bytes as latin-1 (ASCII strings) and as UTF-16LE at both byte offsets
            for view in (data.decode("latin-1"), data.decode("utf-16-le", "replace"),
                         data[1:].decode("utf-16-le", "replace")):
                m = rx.search(view)
                if m:
                    add(rel, 0, m, "<binary>")
                    break
            continue
        for i, line in enumerate(text.splitlines(), 1):
            m = rx.search(line)
            if m:
                add(rel, i, m, line)
    return hits


def uninspected_files(root: Path) -> list[Path]:
    """Files whose content cannot be read as text (binaries, images, archives).

    scan_leftovers only searches their raw bytes for ASCII/UTF-16LE strings, so
    compressed or encoded content is not really inspected; callers report them.
    """
    root = Path(root)
    return [p.relative_to(root) for p in _iter_files(root) if _decode(p.read_bytes()) is None]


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
SECTIONS = ("domains", "netbios", "hosts", "users", "groups", "ous", "cities",
            "service_accounts", "passwords", "other")
TOP_KEYS = set(SECTIONS) | {"allow_leftovers"}
_BASE_FIELDS = {"old", "new", "note", "reason"}
_SECTION_FIELDS = {
    "users": _BASE_FIELDS | {"old_given", "old_surname", "new_given", "new_surname"},
    "service_accounts": _BASE_FIELDS | {"decision"},
}
_USER_REQUIRED = ("old", "new", "old_given", "old_surname", "new_given", "new_surname")


def _validate_map(obj) -> dict:
    if not isinstance(obj, dict):
        raise ValueError("map must be an object")
    unknown = set(obj) - TOP_KEYS
    if unknown:
        raise ValueError(f"unknown top-level keys: {sorted(unknown)}")
    seen: dict[str, str] = {}
    for sec in SECTIONS:
        entries = obj.get(sec, [])
        if not isinstance(entries, list):
            raise ValueError(f"{sec}: must be a list of objects with old/new")
        allowed = _SECTION_FIELDS.get(sec, _BASE_FIELDS)
        new_seen: dict[str, str] = {}
        for i, e in enumerate(entries):
            where = f"{sec}[{i}]"
            if not isinstance(e, dict):
                raise ValueError(f"{where}: must be an object")
            bad = set(e) - allowed
            if bad:
                raise ValueError(f"{where}: unknown field(s) {sorted(bad)}")
            if any(not isinstance(v, str) for v in e.values()):
                raise ValueError(f"{where}: all fields must be strings")
            old = e.get("old")
            if not old:
                raise ValueError(f"{where}: missing 'old'")
            keep = False
            if sec == "service_accounts":
                dec = e.get("decision")
                if dec not in ("keep", "rename"):
                    raise ValueError(f"{where}: decision must be 'keep' or 'rename'")
                keep = dec == "keep"
            if sec == "users":
                missing = [f for f in _USER_REQUIRED if not e.get(f)]
                if missing:
                    raise ValueError(f"{where}: missing {missing}")
            if sec == "users":
                want = e["new_given"].lower() + "." + e["new_surname"].lower()
                if e["new"] != want:
                    raise ValueError(
                        f"{where}: new sAMAccountName {e['new']!r} must be lowercase "
                        f"first.last of the new name ({want!r})")
            if not keep and not e.get("new"):
                raise ValueError(f"{where}: missing 'new'")
            if not keep:
                if e["new"] in new_seen:
                    raise ValueError(
                        f"duplicate new value {e['new']!r} in {where} (already used by {new_seen[e['new']]})")
                new_seen[e["new"]] = where
            if old in seen:
                raise ValueError(f"duplicate old key {old!r} in {where} (already in {seen[old]})")
            seen[old] = where
    allow = obj.get("allow_leftovers", [])
    if not isinstance(allow, list) or any(not isinstance(a, str) for a in allow):
        raise ValueError("allow_leftovers: must be a list of strings")
    return obj


def load_map_full(path: Path) -> dict:
    """Load and strictly validate a rename map (JSON, or YAML if PyYAML exists)."""
    raw = Path(path).read_text(encoding="utf-8")
    if Path(path).suffix.lower() in (".yml", ".yaml"):
        try:
            import yaml
        except ImportError:
            raise SystemExit("PyYAML is required for a YAML map (or pass a .json map)")
        obj = yaml.safe_load(raw)
    else:
        obj = json.loads(raw)
    return _validate_map(obj)


def load_map(path: Path) -> list[tuple[str, str]]:
    """Return (old, new) pairs; service_accounts with decision keep produce none."""
    obj = load_map_full(path)
    return [(e["old"], e["new"]) for sec in SECTIONS for e in obj.get(sec, [])
            if e.get("decision") != "keep"]


def load_allow(path: Path | None) -> list[str]:
    if not path:
        return []
    return [l.rstrip("\r\n") for l in Path(path).read_text(encoding="utf-8").splitlines()
            if l.strip() and not l.lstrip().startswith("#")]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--map", required=True)
    ap.add_argument("--src")
    ap.add_argument("--dst")
    ap.add_argument("--scan", metavar="ROOT",
                    help="scan-only mode: leftover scan + JSON check of ROOT, no copy (no --src/--dst)")
    ap.add_argument("--allow-file")
    ap.add_argument("--force", action="store_true",
                    help="write into a non-empty --dst (existing files are never deleted)")
    ap.add_argument("--user-config", action="append", default=[],
                    help="extra JSON file (path relative to --src) to get the per-user pass; "
                         "lab data/config.json files are always handled")
    ap.add_argument("--text-ext", action="append", help="extra text extension (e.g. .foo)")
    a = ap.parse_args(argv)

    full = load_map_full(Path(a.map))
    mapping = load_map(Path(a.map))
    old_keys = [o for o, n in mapping if o != n]
    allow = load_allow(a.allow_file) + full.get("allow_leftovers", [])
    if a.scan:
        if a.src or a.dst:
            print("ERROR: --scan cannot be combined with --src/--dst")
            return 2
        return _scan_main(Path(a.scan), old_keys, allow)
    if not (a.src and a.dst):
        ap.error("--src and --dst are required (or use --scan ROOT)")
    dst_p = Path(a.dst)
    if dst_p.exists() and not dst_p.is_dir():
        print(f"ERROR: {dst_p} exists and is not a directory")
        return 2
    if dst_p.exists() and any(dst_p.iterdir()) and not a.force:
        print(f"ERROR: {dst_p} exists and is not empty; pass --force to write into it")
        return 2
    exts = set(DEFAULT_TEXT_EXTS) | {e.lower() for e in (a.text_ext or [])}
    rep = rename_tree(Path(a.src), Path(a.dst), mapping, exts,
                      users=full.get("users"), user_config_files=a.user_config)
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
    hits = scan_leftovers(Path(a.dst), old_keys, allow)
    for h in hits:
        print(f"LEFTOVER {h.path.as_posix()}:{h.line_no}: [{h.key}] {h.line.strip()[:160]}")
        rc = rc or 1
    print("OK" if rc == 0 else f"FAILED (exit {rc})")
    return rc


def _scan_main(root: Path, old_keys, allow) -> int:
    if not root.is_dir():
        print(f"ERROR: {root} is not a directory")
        return 2
    rc = 0
    for e in validate_json(root):
        print(f"ERROR: {e}")
        rc = 1
    hits = scan_leftovers(root, old_keys, allow)
    for h in hits:
        print(f"LEFTOVER {h.path.as_posix()}:{h.line_no}: [{h.key}] {h.line.strip()[:160]}")
        rc = 1
    skipped = uninspected_files(root)
    print(f"scanned {root.as_posix()} for {len(old_keys)} old keys: {len(hits)} leftover hit(s)")
    print(f"files not inspected as text ({len(skipped)}; raw bytes searched as ASCII/UTF-16LE only):")
    for p in skipped:
        print(f"  {p.as_posix()}")
    print("OK" if rc == 0 else f"FAILED (exit {rc})")
    return rc


if __name__ == "__main__":
    sys.exit(main())
