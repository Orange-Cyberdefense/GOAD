"""Tests for scripts/check_lab_consistency.py (lab config cross-reference checker)."""
import copy
import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import check_lab_consistency as clc  # noqa: E402

GOOD = {
    "lab": {
        "hosts": {
            "dc01": {
                "hostname": "corp-dc1", "type": "dc", "domain": "corp.net", "path": "DC=corp,DC=net",
                "local_groups": {"Administrators": ["corp\\anna.keller", "corp\\Finance"],
                                 "Remote Desktop Users": ["CORP\\Finance"]},
                "scripts": ["s.ps1"],
                "vulns_vars": {
                    "credentials": {"TERMSRV/eu-sql1": {"username": "eu\\ben.weber", "secret": "x",
                                                         "runas": "eu\\ben.weber", "runas_password": "x"}},
                    "autologon": {"ben.weber": {"username": "eu\\ben.weber", "password": "x"}},
                    "adcs_esc7": {"anna": {"ca_manager": "corp\\anna.keller"}},
                    "adcs_esc13": {"esc13": {"adcs_esc13_group": "Finance", "adcs_esc13_template": "ESC13"}},
                    "files": {"letter": {"src": "dc01/note.txt", "dest": "C:\\note.txt"}},
                },
                "security_vars": {"account_is_sensitive": {"anna": {"account": "anna.keller"}}},
            },
            "srv01": {
                "hostname": "eu-sql1", "type": "server", "domain": "eu.corp.net", "path": "DC=eu,DC=corp,DC=net",
                "local_groups": {"Administrators": ["eu\\ben.weber"]},
                "vulns_vars": {
                    "shares": {"docs": {"path": "C:\\docs", "full": "EU\\Engineering",
                                        "change": "EU\\ben.weber,EU\\clara.fischer", "read": "Users"}},
                    "permissions": {"up": {"path": "C:\\x", "user": "IIS_IUSRS", "rights": "FullControl"}},
                },
                "mssql": {
                    "sa_password": "x", "svcaccount": "sql_svc",
                    "sysadmins": ["EU\\ben.weber"],
                    "executeaslogin": {"EU\\clara.fischer": "sa", "EU\\ben.weber": "EU\\clara.fischer"},
                    "executeasuser": {"x": {"user": "EU\\clara.fischer", "db": "master", "impersonate": "dbo"}},
                    "linked_servers": {"CORP-DC1": {"data_src": "corp-dc1.corp.net",
                                                    "users_mapping": [{"local_login": "EU\\ben.weber",
                                                                       "remote_login": "sa",
                                                                       "remote_password": "x"}]}},
                },
            },
            "dc03": {"hostname": "partner-dc1", "type": "dc", "domain": "partner.net", "path": "DC=partner,DC=net"},
        },
        "domains": {
            "corp.net": {
                "dc": "dc01", "netbios_name": "CORP", "trust": "",
                "laps_readers": ["anna.keller", "Finance"],
                "organisation_units": {"Treasury": {"path": "DC=corp,DC=net"}},
                "groups": {"global": {"Finance": {"managed_by": "anna.keller", "path": "OU=Treasury,DC=corp,DC=net",
                                                  "members": ["CORP\\anna.keller"]},
                                      "Domain Admins": {"managed_by": "Administrator",
                                                        "members": ["CORP\\Finance"]}},
                           "domainlocal": {"Partner Access": {"path": "CN=Users,DC=corp,DC=net"}}},
                "multi_domain_groups_member": {"Partner Access": ["eu.corp.net\\ben.weber"]},
                "acls": {"a1": {"for": "anna.keller", "to": "Finance", "right": "GenericAll"},
                         "a2": {"for": "Finance", "to": "corp-dc1$", "right": "GenericAll"},
                         "a3": {"for": "anna.keller", "to": "CN=AdminSDHolder,CN=System,DC=corp,DC=net",
                                "right": "GenericAll"},
                         "a4": {"for": "NT AUTHORITY\\ANONYMOUS LOGON", "to": "DC=corp,DC=net",
                                "right": "ReadProperty"}},
                "users": {"anna.keller": {"firstname": "Anna", "surname": "Keller", "groups": ["Finance", "Domain Admins"],
                                          "path": "OU=Treasury,DC=corp,DC=net"}},
            },
            "eu.corp.net": {
                "dc": "srv01", "netbios_name": "EU", "trust": "",
                "groups": {"global": {"Engineering": {"managed_by": "ben.weber",
                                                      "path": "CN=Users,DC=Eu,DC=corp,DC=net"}}},
                "users": {
                    "ben.weber": {"firstname": "Ben", "surname": "Weber", "groups": ["Engineering"]},
                    "clara.fischer": {"firstname": "Clara", "surname": "Fischer", "groups": []},
                    "sql_svc": {"firstname": "sql", "surname": "service", "groups": []},
                },
            },
            "partner.net": {
                "dc": "dc03", "netbios_name": "PARTNER", "trust": "corp.net",
                "gmsa": {"g": {"gMSA_Name": "gmsaApp", "gMSA_HostNames": ["eu-sql1"]}},
                "acls": {"g1": {"for": "gmsaApp$", "to": "dan.novak", "right": "GenericAll"}},
                "users": {"dan.novak": {"firstname": "Dan", "surname": "Novak", "groups": []},
                          "sql_svc": {"firstname": "sql", "surname": "service", "groups": []}},
            },
        },
    }
}


def make_lab(tmp_path, cfg=None, files=("files/dc01/note.txt", "scripts/s.ps1")):
    lab = tmp_path / "LAB"
    (lab / "data").mkdir(parents=True)
    (lab / "data" / "config.json").write_text(json.dumps(cfg if cfg is not None else GOOD, indent=2))
    for f in files:
        (lab / f).parent.mkdir(parents=True, exist_ok=True)
        (lab / f).write_text("x")
    return lab


def check(lab):
    return clc.check_lab(lab, service_accounts={"sql_svc"})


def mutate(fn):
    cfg = copy.deepcopy(GOOD)
    fn(cfg["lab"])
    return cfg


def test_good_lab_ok(tmp_path):
    assert check(make_lab(tmp_path)) == []


def test_cli_ok(tmp_path):
    lab = make_lab(tmp_path)
    r = subprocess.run([sys.executable, str(ROOT / "scripts" / "check_lab_consistency.py"), str(lab),
                        "--service-account", "sql_svc"], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
    assert r.stdout.strip() == "OK"


def test_cli_reports_errors(tmp_path):
    lab = make_lab(tmp_path, mutate(lambda l: l["hosts"]["dc01"].update(domain="nope.net")))
    r = subprocess.run([sys.executable, str(ROOT / "scripts" / "check_lab_consistency.py"), str(lab),
                        "--service-account", "sql_svc"], capture_output=True, text=True)
    assert r.returncode == 1
    assert "nope.net" in r.stdout and "OK" not in r.stdout.splitlines()


def test_service_accounts_from_lab_map(tmp_path):
    lab = make_lab(tmp_path)
    (lab / "rename-map.json").write_text(json.dumps(
        {"service_accounts": [{"old": "sql_svc", "decision": "keep"},
                              {"old": "oldGmsa", "decision": "rename", "new": "gmsaApp"}]}))
    assert clc.check_lab(lab) == []
    assert clc.check_lab(make_lab(tmp_path / "b"))  # no map, no exemption -> sql_svc errors


@pytest.mark.parametrize("name,fn,needle", [
    ("group member", lambda l: l["domains"]["corp.net"]["groups"]["global"]["Finance"]["members"].append("CORP\\ghost"), "ghost"),
    ("managed_by", lambda l: l["domains"]["corp.net"]["groups"]["global"]["Finance"].update(managed_by="ghost"), "ghost"),
    ("user groups", lambda l: l["domains"]["corp.net"]["users"]["anna.keller"]["groups"].append("Ghosts"), "Ghosts"),
    ("acl for", lambda l: l["domains"]["corp.net"]["acls"]["a1"].update({"for": "ghost"}), "ghost"),
    ("acl to", lambda l: l["domains"]["corp.net"]["acls"]["a1"].update(to="ghost"), "ghost"),
    ("acl computer", lambda l: l["domains"]["corp.net"]["acls"]["a2"].update(to="ghost-dc$"), "ghost-dc$"),
    ("acl dn", lambda l: l["domains"]["corp.net"]["acls"]["a3"].update(to="CN=X,DC=old,DC=local"), "DC=old"),
    ("local group", lambda l: l["hosts"]["dc01"]["local_groups"]["Administrators"].append("corp\\ghost"), "ghost"),
    ("local group domain", lambda l: l["hosts"]["dc01"]["local_groups"]["Administrators"].append("north\\anna.keller"), "north"),
    ("mdgm member", lambda l: l["domains"]["corp.net"]["multi_domain_groups_member"]["Partner Access"].append("eu.corp.net\\ghost"), "ghost"),
    ("mdgm group", lambda l: l["domains"]["corp.net"]["multi_domain_groups_member"].update(Ghosts=[]), "Ghosts"),
    ("credentials", lambda l: l["hosts"]["dc01"]["vulns_vars"]["credentials"]["TERMSRV/eu-sql1"].update(runas="eu\\ghost"), "ghost"),
    ("autologon", lambda l: l["hosts"]["dc01"]["vulns_vars"]["autologon"]["ben.weber"].update(username="eu\\ghost"), "ghost"),
    ("ca_manager", lambda l: l["hosts"]["dc01"]["vulns_vars"]["adcs_esc7"]["anna"].update(ca_manager="corp\\ghost"), "ghost"),
    ("esc13 group", lambda l: l["hosts"]["dc01"]["vulns_vars"]["adcs_esc13"]["esc13"].update(adcs_esc13_group="Ghosts"), "Ghosts"),
    ("share acl", lambda l: l["hosts"]["srv01"]["vulns_vars"]["shares"]["docs"].update(change="EU\\ben.weber,EU\\ghost"), "ghost"),
    ("sensitive", lambda l: l["hosts"]["dc01"]["security_vars"]["account_is_sensitive"]["anna"].update(account="ghost"), "ghost"),
    ("laps readers", lambda l: l["domains"]["corp.net"]["laps_readers"].append("ghost"), "ghost"),
    ("sysadmins", lambda l: l["hosts"]["srv01"]["mssql"]["sysadmins"].append("EU\\ghost"), "ghost"),
    ("executeaslogin key", lambda l: l["hosts"]["srv01"]["mssql"]["executeaslogin"].update({"EU\\ghost": "sa"}), "ghost"),
    ("executeaslogin value", lambda l: l["hosts"]["srv01"]["mssql"]["executeaslogin"].update({"EU\\clara.fischer": "EU\\ghost"}), "ghost"),
    ("executeasuser", lambda l: l["hosts"]["srv01"]["mssql"]["executeasuser"]["x"].update(user="EU\\ghost"), "ghost"),
    ("linked login", lambda l: l["hosts"]["srv01"]["mssql"]["linked_servers"]["CORP-DC1"]["users_mapping"][0].update(local_login="EU\\ghost"), "ghost"),
    ("linked data_src", lambda l: l["hosts"]["srv01"]["mssql"]["linked_servers"]["CORP-DC1"].update(data_src="old.corp.net"), "old.corp.net"),
    ("svcaccount", lambda l: l["hosts"]["srv01"]["mssql"].update(svcaccount="ghost_svc"), "ghost_svc"),
    ("gmsa host", lambda l: l["domains"]["partner.net"]["gmsa"]["g"].update(gMSA_HostNames=["ghost"]), "ghost"),
    ("host domain", lambda l: l["hosts"]["dc01"].update(domain="nope.net"), "nope.net"),
    ("host path", lambda l: l["hosts"]["dc01"].update(path="DC=old,DC=local"), "DC=old"),
    ("hostname length", lambda l: l["hosts"]["dc01"].update(hostname="a-very-long-hostname"), "15"),
    ("domain dc", lambda l: l["domains"]["corp.net"].update(dc="dc09"), "dc09"),
    ("trust", lambda l: l["domains"]["partner.net"].update(trust="old.local"), "old.local"),
    ("dup surname", lambda l: l["domains"]["partner.net"]["users"]["dan.novak"].update(surname="Keller"), "Keller"),
    ("sam rule", lambda l: l["domains"]["partner.net"]["users"]["dan.novak"].update(firstname="Daniel"), "daniel.novak"),
    ("dup group", lambda l: l["domains"]["eu.corp.net"]["groups"]["global"].update(Finance={}), "Finance"),
    ("user path", lambda l: l["domains"]["corp.net"]["users"]["anna.keller"].update(path="OU=Nowhere,DC=corp,DC=net"), "Nowhere"),
])
def test_detects(tmp_path, name, fn, needle):
    errs = check(make_lab(tmp_path, mutate(fn)))
    assert errs, name
    assert any(needle in e for e in errs), (name, errs)


def test_dup_sam_across_domains(tmp_path):
    def fn(l):
        l["domains"]["partner.net"]["users"]["anna.keller"] = {"firstname": "Anna", "surname": "Keller", "groups": []}
    errs = check(make_lab(tmp_path, mutate(fn)))
    assert any("anna.keller" in e and "sAMAccountName" in e for e in errs), errs


def test_missing_file_and_script(tmp_path):
    errs = check(make_lab(tmp_path, files=()))
    assert any("dc01/note.txt" in e for e in errs)
    assert any("s.ps1" in e for e in errs)


def test_invalid_json_anywhere(tmp_path):
    lab = make_lab(tmp_path)
    (lab / "providers").mkdir()
    (lab / "providers" / "x.json").write_text("{bad")
    assert any("x.json" in e for e in check(lab))


def test_invalid_config_json(tmp_path):
    lab = make_lab(tmp_path)
    (lab / "data" / "config.json").write_text("{bad")
    errs = check(lab)
    assert len(errs) == 1 and "config.json" in errs[0]
