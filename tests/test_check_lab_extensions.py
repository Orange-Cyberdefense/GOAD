"""Tests for the extension-aware mode of scripts/check_lab_consistency.py.

An extension's data/config.json holds a `lab_extension` object that the
extension playbooks merge into the lab config with combine(recursive=True);
check_lab(..., extensions=[...]) checks the merged result.
"""
import copy
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))

import check_lab_consistency as clc  # noqa: E402
from test_check_lab_consistency import GOOD, make_lab  # noqa: E402

EXT_GOOD = {
    "lab_extension": {
        "hosts": {
            "srv09": {
                "hostname": "corp-mail1", "type": "server", "domain": "corp.net", "path": "DC=corp,DC=net",
                "local_groups": {"Administrators": ["corp\\lena.vogt"],
                                 "Remote Desktop Users": ["corp\\Vendor Management"]},
            }
        },
        "domains": {
            "corp.net": {
                "organisation_units": {},
                "groups": {"global": {"Vendor Management": {"managed_by": "lena.vogt",
                                                            "path": "OU=Treasury,DC=corp,DC=net"}}},
                "users": {"lena.vogt": {"firstname": "Lena", "surname": "Vogt",
                                        "groups": ["Vendor Management", "Finance"],
                                        "path": "OU=Treasury,DC=corp,DC=net"}},
            }
        },
    }
}
EXT_JSON = {"name": "corp-mail", "description": "Add a mail server",
            "machines": ["srv09 (corp-mail1.corp.net)"], "compatibility": ["LAB"]}


def make_ext(tmp_path, name="corp-mail", cfg=None, ext_json=None):
    ext = tmp_path / "extensions" / name
    ext.mkdir(parents=True)
    if cfg is not False:
        (ext / "data").mkdir()
        (ext / "data" / "config.json").write_text(json.dumps(cfg if cfg is not None else EXT_GOOD, indent=2))
    if ext_json is not False:
        (ext / "extension.json").write_text(json.dumps(ext_json if ext_json is not None else EXT_JSON))
    return ext


def ext_mutate(fn):
    cfg = copy.deepcopy(EXT_GOOD)
    fn(cfg["lab_extension"])
    return cfg


def check(lab, *exts):
    return clc.check_lab(lab, service_accounts={"sql_svc"}, extensions=list(exts))


def test_merge_is_recursive_and_lists_replace():
    a = {"x": {"y": 1, "l": [1, 2]}, "k": 1}
    b = {"x": {"z": 2, "l": [3]}}
    assert clc.merge_recursive(a, b) == {"x": {"y": 1, "z": 2, "l": [3]}, "k": 1}
    assert a == {"x": {"y": 1, "l": [1, 2]}, "k": 1}  # inputs untouched


def test_good_extension_ok(tmp_path):
    assert check(make_lab(tmp_path), make_ext(tmp_path)) == []


def test_extension_without_data_config_ok(tmp_path):
    ext = make_ext(tmp_path, name="siem", cfg=False,
                   ext_json={"name": "siem", "description": "d", "machines": ["siem"], "compatibility": ["*"]})
    assert check(make_lab(tmp_path), ext) == []


def test_extension_user_referenced_but_missing(tmp_path):
    cfg = ext_mutate(lambda e: e["hosts"]["srv09"]["local_groups"]["Administrators"].append("corp\\ghost.user"))
    errs = check(make_lab(tmp_path), make_ext(tmp_path, cfg=cfg))
    assert any("ghost.user" in e for e in errs), errs


def test_extension_group_missing(tmp_path):
    cfg = ext_mutate(lambda e: e["domains"]["corp.net"]["users"]["lena.vogt"]["groups"].append("Arryn"))
    errs = check(make_lab(tmp_path), make_ext(tmp_path, cfg=cfg))
    assert any("Arryn" in e for e in errs), errs


def test_extension_surname_collides_with_lab(tmp_path):
    def f(e):
        u = e["domains"]["corp.net"]["users"].pop("lena.vogt")
        u["surname"] = "Weber"
        e["domains"]["corp.net"]["users"]["lena.weber"] = u
        e["hosts"]["srv09"]["local_groups"]["Administrators"] = ["corp\\lena.weber"]
        e["domains"]["corp.net"]["groups"]["global"]["Vendor Management"]["managed_by"] = "lena.weber"
    errs = check(make_lab(tmp_path), make_ext(tmp_path, cfg=ext_mutate(f)))
    assert any("Weber" in e and "surname" in e for e in errs), errs


def test_extension_hostname_collides_with_lab(tmp_path):
    cfg = ext_mutate(lambda e: e["hosts"]["srv09"].update(hostname="eu-sql1"))
    ej = dict(EXT_JSON, machines=["srv09 (eu-sql1.corp.net)"])
    errs = check(make_lab(tmp_path), make_ext(tmp_path, cfg=cfg, ext_json=ej))
    assert any("eu-sql1" in e for e in errs), errs


def test_extension_unknown_ou(tmp_path):
    cfg = ext_mutate(lambda e: e["domains"]["corp.net"]["users"]["lena.vogt"].update(path="OU=Vale,DC=corp,DC=net"))
    errs = check(make_lab(tmp_path), make_ext(tmp_path, cfg=cfg))
    assert any("Vale" in e for e in errs), errs


def test_two_extensions_conflicting_hostnames(tmp_path):
    lab = make_lab(tmp_path)
    e1 = make_ext(tmp_path, "a")
    cfg2 = copy.deepcopy(EXT_GOOD)
    cfg2["lab_extension"]["hosts"] = {"srv08": dict(cfg2["lab_extension"]["hosts"]["srv09"])}
    e2 = make_ext(tmp_path, "b", cfg=cfg2, ext_json=dict(EXT_JSON, machines=["srv08 (corp-mail1.corp.net)"]))
    errs = check(lab, e1, e2)
    assert any("corp-mail1" in e for e in errs), errs


def test_extension_missing_lab_extension_key(tmp_path):
    errs = check(make_lab(tmp_path), make_ext(tmp_path, cfg={"hosts": {}}))
    assert any("lab_extension" in e for e in errs), errs


def test_extension_invalid_json(tmp_path):
    ext = make_ext(tmp_path)
    (ext / "data" / "config.json").write_text("{ nope")
    errs = check(make_lab(tmp_path), ext)
    assert any("corp-mail" in e and "invalid JSON" in e for e in errs), errs


def test_extension_dir_missing(tmp_path):
    errs = check(make_lab(tmp_path), tmp_path / "extensions" / "nothere")
    assert any("nothere" in e for e in errs), errs


def test_machines_list_must_match_config(tmp_path):
    ext = make_ext(tmp_path, ext_json=dict(EXT_JSON, machines=["srv09 (old-mail.corp.net)"]))
    errs = check(make_lab(tmp_path), ext)
    assert any("machines" in e and "old-mail" in e for e in errs), errs


def test_machines_list_unknown_host_key(tmp_path):
    ext = make_ext(tmp_path, ext_json=dict(EXT_JSON, machines=["srv77 (corp-mail1.corp.net)"]))
    errs = check(make_lab(tmp_path), ext)
    assert any("machines" in e and "srv77" in e for e in errs), errs


def test_lab_config_not_modified_on_disk(tmp_path):
    lab = make_lab(tmp_path)
    before = (lab / "data" / "config.json").read_text()
    check(lab, make_ext(tmp_path))
    assert (lab / "data" / "config.json").read_text() == before
    assert json.loads(before) == GOOD


def test_cli_extension_flag(tmp_path):
    lab = make_lab(tmp_path)
    ext = make_ext(tmp_path, cfg=ext_mutate(lambda e: e["hosts"]["srv09"].update(domain="nope.net")),
                   ext_json=dict(EXT_JSON, machines=["srv09 (corp-mail1.nope.net)"]))
    script = str(ROOT / "scripts" / "check_lab_consistency.py")
    r = subprocess.run([sys.executable, script, str(lab), "--service-account", "sql_svc",
                        "--extension", str(ext)], capture_output=True, text=True)
    assert r.returncode == 1, r.stdout + r.stderr
    assert "nope.net" in r.stdout
    r = subprocess.run([sys.executable, script, str(lab), "--service-account", "sql_svc",
                        "--extension", str(make_ext(tmp_path, "ok"))], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
    assert r.stdout.strip() == "OK"
