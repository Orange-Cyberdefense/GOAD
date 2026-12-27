"""Tests for scripts/apextask_extensions.py (APEXTASK extension copies: fixups and gates)."""
import json
import re
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import apextask_extensions as ax  # noqa: E402
import check_lab_consistency as clc  # noqa: E402

UPSTREAM = ["ws01", "exchange", "lx01", "elk", "wazuh", "guacamole"]


# ------------------------------------------------------------------ unit
def test_extension_ids():
    assert ax.EXTENSIONS == {
        "ws01": "apextask-ws1", "exchange": "apextask-exchange", "lx01": "apextask-lx01",
        "elk": "apextask-elk", "wazuh": "apextask-wazuh", "guacamole": "apextask-guacamole"}


def test_line_edit_exact_count_and_crlf(tmp_path):
    f = tmp_path / "a.yml"
    f.write_bytes(b"loop:\r\n  - ws01\r\n  - lx01\r\n")
    ax.apply_line_edits(f, [("  - ws01", "  - apextask-ws1"), ("  - lx01", None)])
    assert f.read_bytes() == b"loop:\r\n  - apextask-ws1\r\n"


def test_line_edit_missing_line_fails(tmp_path):
    f = tmp_path / "a.yml"
    f.write_text("x\n")
    with pytest.raises(ax.FixupError):
        ax.apply_line_edits(f, [("y", "z")])


def test_line_edit_ambiguous_line_fails(tmp_path):
    f = tmp_path / "a.yml"
    f.write_text("y\ny\n")
    with pytest.raises(ax.FixupError):
        ax.apply_line_edits(f, [("y", "z")])


def test_fix_extension_json(tmp_path):
    d = tmp_path / "apextask-exchange"
    d.mkdir()
    (d / "extension.json").write_text(json.dumps(
        {"name": "exchange", "description": "Add an exchange to goad lab", "machines": ["srv01 (h.d)"],
         "compatibility": ["GOAD", "GOAD-Light"], "impact": "x"}))
    ax.fix_extension_json(d, "apextask-exchange", "Add an Exchange server to the APEXTASK lab")
    obj = json.loads((d / "extension.json").read_text())
    assert obj == {"name": "apextask-exchange", "description": "Add an Exchange server to the APEXTASK lab",
                   "machines": ["srv01 (h.d)"], "compatibility": ["APEXTASK"], "impact": "x"}
    assert list(obj) == ["name", "description", "machines", "compatibility", "impact"]


def test_fix_extension_json_rejects_goad_description(tmp_path):
    d = tmp_path / "x"
    d.mkdir()
    (d / "extension.json").write_text(json.dumps({"name": "x", "description": "Add x to GOAD",
                                                  "compatibility": ["*"]}))
    with pytest.raises(ax.FixupError):
        ax.fix_extension_json(d, "x", None)


def _zip(path, files):
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for n, data in files.items():
            z.writestr(n, data)


def test_verify_archive_ok_and_changed(tmp_path):
    up, cp = tmp_path / "up.zip", tmp_path / "cp.zip"
    _zip(up, {"a.txt": "clean text"})
    cp.write_bytes(up.read_bytes())
    assert ax.verify_archive(cp, up, ["winterfell"], tmp_path / "x1") == []
    _zip(cp, {"a.txt": "clean text!"})
    errs = ax.verify_archive(cp, up, ["winterfell"], tmp_path / "x2")
    assert errs and "differs" in errs[0]


def test_verify_archive_content_hit(tmp_path):
    up = tmp_path / "up.zip"
    _zip(up, {"a.txt": "welcome to winterfell"})
    errs = ax.verify_archive(up, up, ["winterfell"], tmp_path / "x")
    assert any("winterfell" in e for e in errs)


# ------------------------------------------------- generated tree (real repo)
GEN = [ROOT / "extensions" / d for d in ax.EXTENSIONS.values()]
needs_gen = pytest.mark.skipif(not all(d.is_dir() for d in GEN), reason="extension copies not generated")


@needs_gen
@pytest.mark.parametrize("src,dst", sorted(ax.EXTENSIONS.items()))
def test_generated_extension_json(src, dst):
    obj = json.loads((ROOT / "extensions" / dst / "extension.json").read_text(encoding="utf-8"))
    assert obj["name"] == dst
    assert obj["compatibility"] == ["APEXTASK"]
    assert "goad" not in obj["description"].lower()
    up = json.loads((ROOT / "extensions" / src / "extension.json").read_text(encoding="utf-8"))
    assert set(obj) == set(up)


@needs_gen
def test_generated_machines_hostnames():
    m = {d: json.loads((ROOT / "extensions" / d / "extension.json").read_text(encoding="utf-8"))["machines"]
         for d in ("apextask-ws1", "apextask-exchange", "apextask-lx01")}
    assert m["apextask-ws1"] == ["ws01 (apextask-ws1.apextask.net)"]
    assert m["apextask-exchange"] == ["srv01 (apextask-exch1.apextask.net)"]
    assert m["apextask-lx01"] == ["lx01"]
    cfg = json.loads((ROOT / "extensions" / "apextask-lx01" / "data" / "config.json").read_text(encoding="utf-8"))
    assert cfg["lab_extension"]["hosts"]["lx01"]["hostname"] == "apextask-lx1"


_HOST_IP = re.compile(r"^(\S+)\s+ansible_host=(\S+)", re.M)


@needs_gen
@pytest.mark.parametrize("src,dst", sorted(ax.EXTENSIONS.items()))
def test_inventory_keys_and_ips_unchanged(src, dst):
    up = (ROOT / "extensions" / src / "inventory").read_text(encoding="utf-8")
    cp = (ROOT / "extensions" / dst / "inventory").read_text(encoding="utf-8")
    assert _HOST_IP.findall(cp) == _HOST_IP.findall(up)
    assert _HOST_IP.findall(up)


@needs_gen
def test_same_file_layout_as_upstream():
    for src, dst in ax.EXTENSIONS.items():
        a = sorted(p.relative_to(ROOT / "extensions" / src).as_posix()
                   for p in (ROOT / "extensions" / src).rglob("*") if p.is_file())
        b = sorted(p.relative_to(ROOT / "extensions" / dst).as_posix()
                   for p in (ROOT / "extensions" / dst).rglob("*") if p.is_file())
        assert a == b, dst


@needs_gen
def test_guacamole_reads_renamed_sibling_configs():
    text = (ROOT / "extensions" / "apextask-guacamole" / "ansible" / "install.yml").read_text(encoding="utf-8")
    loop = re.search(r'file: "\.\./\.\./\{\{ item \}\}/data/config\.json"\s+name: ext_config\s+loop:\s+((?:\s*- \S+)+)',
                     text)
    items = re.findall(r"- (\S+)", loop.group(1))
    assert items == ["apextask-exchange", "apextask-lx01", "apextask-ws1"]
    for i in items:
        assert (ROOT / "extensions" / i / "data" / "config.json").is_file()


@needs_gen
def test_generated_configs_consistent_with_lab():
    errs = clc.check_lab(ROOT / "ad" / "APEXTASK", extensions=GEN)
    assert errs == []


@needs_gen
def test_exchange_users_and_groups_from_map():
    cfg = json.loads((ROOT / "extensions" / "apextask-exchange" / "data" / "config.json").read_text(encoding="utf-8"))
    d = cfg["lab_extension"]["domains"]["apextask.net"]
    assert set(d["users"]) == {"laura.bishop", "roman.vogel"}
    assert list(d["groups"]["global"]) == ["Vendor Management"]
    assert {u["path"] for u in d["users"].values()} == {"OU=Headquarters,DC=apextask,DC=net"}
    assert cfg["lab_extension"]["hosts"]["srv01"]["hostname"] == "apextask-exch1"


def test_upstream_extensions_unchanged():
    r = subprocess.run(["git", "diff", "--stat", "HEAD", "--"] + [f"extensions/{e}" for e in UPSTREAM],
                       cwd=ROOT, capture_output=True, text=True)
    assert r.returncode == 0 and r.stdout.strip() == ""
