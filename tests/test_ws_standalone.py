"""Tests for the hand-authored standalone workgroup endpoint extension (extensions/ws-standalone)."""
import json
import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
EXT = ROOT / "extensions" / "ws-standalone"
IP_SUFFIX = ".33"


def _files():
    return [p for p in EXT.rglob("*") if p.is_file()]


def _text(p):
    return p.read_text(encoding="utf-8")


def test_json_and_yaml_parse():
    json.loads(_text(EXT / "extension.json"))
    json.loads(_text(EXT / "data" / "config.json"))
    docs = yaml.safe_load(_text(EXT / "ansible" / "install.yml"))
    assert isinstance(docs, list) and docs
    yaml.safe_load(_text(EXT / "providers" / "ludus" / "config.yml"))


def test_extension_metadata():
    ext = json.loads(_text(EXT / "extension.json"))
    assert ext["name"] == "ws-standalone"
    assert ext["compatibility"] == ["APEXTASK"]
    assert ext["machines"] == ["byod1 (apextask-byod1, workgroup)"]
    assert ext["description"] and ext["impact"]


def test_host_entry_and_azure_vm():
    host = json.loads(_text(EXT / "data" / "config.json"))["lab_extension"]["hosts"]["byod1"]
    assert host["hostname"] == "apextask-byod1"
    assert len(host["hostname"]) <= 15  # NetBIOS limit
    tf = _text(EXT / "providers" / "azure" / "windows.tf")
    for needle in ['"byod1" = {', 'name               = "byod1"', '"MicrosoftWindowsDesktop"',
                   '"office-365"', '"win10-22h2-avd-m365"', '"{{ip_range}}.33"', '"Standard_B2s"']:
        assert needle in tf
    pw = re.search(r'password\s*=\s*"([^"]+)"', tf).group(1)
    assert len(pw) >= 12
    assert pw == host["local_admin_password"]  # inventory/azure WinRM password matches
    assert pw in _text(EXT / "inventory")


def test_local_users_present():
    users = json.loads(_text(EXT / "data" / "config.json"))["lab_extension"]["hosts"]["byod1"]["local_users"]
    assert users["localadmin"]["groups"] == ["Administrators"]
    assert users["kevin.walsh"]["groups"] == ["Users"]
    pws = [u["password"] for u in users.values()]
    assert all(len(p) >= 12 for p in pws) and len(set(pws)) == len(pws)


def test_dns_toward_dc1():
    install = _text(EXT / "ansible" / "install.yml")
    assert "win_dns_client" in install
    host = json.loads(_text(EXT / "data" / "config.json"))["lab_extension"]["hosts"]["byod1"]
    assert host["dns_server"] == "dc01"  # apextask-dc1 = {{ip_range}}.10
    assert 'dns_domain=dc01' in _text(EXT / "inventory")


def test_no_domain_join():
    forbidden = ["win_domain_membership", "win_domain", "domain_username", "domain_password",
                 "member_domain", "commonwkstn", "adjust_rights", "user_rights", "domain_controller"]
    for p in _files():
        t = _text(p)
        for word in forbidden:
            assert word not in t, f"{word} in {p}"
    host = json.loads(_text(EXT / "data" / "config.json"))["lab_extension"]["hosts"]["byod1"]
    assert "domain" not in host and "path" not in host
    inv = _text(EXT / "inventory")
    assert "[domain]" not in inv and "[extensions]" in inv


def test_ip_33_unused_in_apextask_compatible_azure_providers():
    mine = EXT / "providers" / "azure" / "windows.tf"
    for ext_json in (ROOT / "extensions").glob("*/extension.json"):
        comp = json.loads(_text(ext_json))["compatibility"]
        if "APEXTASK" not in comp and "*" not in comp:
            continue
        for tf in (ext_json.parent / "providers" / "azure").glob("*.tf"):
            if tf == mine:
                continue
            assert not re.search(r"\.33\b", _text(tf)), tf
    for tf in (ROOT / "ad" / "APEXTASK" / "providers" / "azure").glob("*.tf"):
        assert not re.search(r"\.33\b", _text(tf)), tf
    inv = _text(ROOT / "ad" / "APEXTASK" / "providers" / "azure" / "inventory")
    assert not re.search(r"\.33\b", inv)


def test_ip_33_unused_in_apextask_lab_all_providers():
    lab = ROOT / "ad" / "APEXTASK"
    files = [p for p in (lab / "providers").rglob("*") if p.is_file()]
    files += [lab / "data" / "inventory", lab / "data" / "inventory_disable_vagrant"]
    for p in files:
        assert not re.search(r"\.33\b|ip_last_octet:\s*33\b", _text(p)), p
    for ext_json in (ROOT / "extensions").glob("apextask-*/extension.json"):
        for p in (ext_json.parent / "providers").rglob("*"):
            if p.is_file():
                assert not re.search(r"\.33\b|ip_last_octet:\s*33\b", _text(p)), p


def test_no_old_themed_names():
    m = json.loads(_text(ROOT / "ad" / "APEXTASK" / "rename-map.json"))
    olds = []
    for section in ("domains", "hosts", "users", "groups", "cities", "other"):
        for e in m[section]:
            if e.get("decision") == "keep":
                continue
            olds.append(e["old"])
    olds += ["Targaryen", "Lannister", "Stark", "Westeros", "sevenkingdoms", "essos"]
    pat = re.compile("|".join(re.escape(o) for o in sorted(set(olds), key=len, reverse=True)), re.I)
    for p in _files():
        hit = pat.search(_text(p))
        assert not hit, f"old name {hit.group(0)!r} in {p}"


def test_lab_consistency_with_extension():
    import sys
    sys.path.insert(0, str(ROOT / "scripts"))
    import check_lab_consistency as clc
    assert clc.check_lab(ROOT / "ad" / "APEXTASK", extensions=[EXT]) == []
