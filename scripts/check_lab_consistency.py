#!/usr/bin/env python3
"""Cross-reference check of a GOAD-style lab directory (ad/<LAB>).

check_lab(lab_dir) -> list of error strings ([] means consistent). Checks:
  - every *.json file in the lab parses;
  - every principal referenced in groups (members, managed_by, user group lists),
    acls, local_groups, multi_domain_groups_member, laps_readers, vulns_vars,
    security_vars and mssql (sysadmins, executeaslogin keys/values,
    executeasuser, linked-server logins, svcaccount) exists in the referenced
    domain (users, groups, computer/gMSA accounts, or well-known built-ins);
  - DOMAIN\\name prefixes are a known NetBIOS name or FQDN; DNs point at a
    known domain (and existing OUs for user/group paths and ACL targets);
  - every host's domain exists, host path matches it, hostnames <= 15 chars and
    unique; each domain's dc host exists in that domain; trusts, ca_server,
    gMSA host names and linked-server data sources resolve;
  - user surnames unique, sAMAccountNames unique and equal to lowercase
    firstname.surname (service accounts exempt); group names unique across domains;
  - scripts and vulns_vars file sources exist in the lab.

Service accounts come from --service-account, else from <lab>/rename-map.json
(service_accounts: kept old names and renamed new names).

Extension-aware mode (--extension EXT_DIR, repeatable): each extension's
data/config.json `lab_extension` is merged into the lab config the way the
extension playbooks do (combine(recursive=True)) and the merged config is
checked; extension JSON must parse, and extension.json `machines` entries
"key (hostname.domain)" must match the extension's hosts.

CLI: check_lab_consistency.py LAB_DIR [--service-account NAME ...] [--extension EXT_DIR ...]
Prints OK and exits 0, or prints ERROR lines and exits 1.
"""
from __future__ import annotations

import argparse
import copy
import json
import re
import sys
from pathlib import Path

BUILTIN_PRINCIPALS = {
    "administrator", "administrators", "domain admins", "domain users", "domain computers",
    "domain controllers", "domain guests", "enterprise admins", "schema admins", "protected users",
    "remote desktop users", "users", "everyone", "authenticated users", "iis_iusrs", "sa", "guest",
    "guests", "account operators", "backup operators", "server operators", "print operators",
    "dnsadmins", "cert publishers", "group policy creator owners", "krbtgt",
}
BUILTIN_PREFIXES = {"nt authority", "builtin", "nt service"}
HOSTNAME_MAX = 15
REF_KEYS = {"username", "runas", "ca_manager", "user", "account", "local_login"}
GROUP_REF_KEYS = {"adcs_esc13_group"}
SHARE_ACL_KEYS = {"full", "change", "read"}
_DN = re.compile(r"(^|,)\s*(DC|CN|OU)=", re.I)


class _Checker:
    def __init__(self, lab: Path, cfg: dict, service_accounts: set[str]):
        self.lab = lab
        self.svc = {s.lower() for s in service_accounts}
        self.errors: list[str] = []
        lab_cfg = cfg.get("lab", {})
        self.hosts: dict = lab_cfg.get("hosts", {}) or {}
        self.domains: dict = lab_cfg.get("domains", {}) or {}
        self.by_fqdn = {d.lower(): d for d in self.domains}
        self.alias = dict(self.by_fqdn)
        for d, dd in self.domains.items():
            nb = dd.get("netbios_name")
            if isinstance(nb, str) and nb:
                self.alias[nb.lower()] = d
        self.users = {d: {u.lower() for u in (dd.get("users") or {})} for d, dd in self.domains.items()}
        self.groups = {d: {g.lower() for scope in (dd.get("groups") or {}).values() for g in (scope or {})}
                       for d, dd in self.domains.items()}
        self.ous = {d: {o.lower() for o in (dd.get("organisation_units") or {})} for d, dd in self.domains.items()}
        self.computers = {d: set() for d in self.domains}
        self.hostnames = set()
        for h in self.hosts.values():
            hn, dom = h.get("hostname"), h.get("domain")
            if isinstance(hn, str):
                self.hostnames.add(hn.lower())
                if dom in self.computers:
                    self.computers[dom].add(hn.lower() + "$")
        for d, dd in self.domains.items():
            for g in (dd.get("gmsa") or {}).values():
                if isinstance(g, dict) and g.get("gMSA_Name"):
                    self.computers[d].add(g["gMSA_Name"].lower() + "$")

    def err(self, msg: str):
        self.errors.append(msg)

    # ---------------------------------------------------------------- refs
    def dn_domain(self, dn: str):
        dcs = [p.split("=", 1)[1].strip() for p in dn.split(",") if p.strip().lower().startswith("dc=")]
        return ".".join(dcs).lower() if dcs else None

    def check_dn(self, dn: str, where: str, expect: str | None = None, check_ous: bool = False):
        fq = self.dn_domain(dn)
        if fq is None:
            self.err(f"{where}: DN {dn!r} has no DC= components")
            return
        dom = self.by_fqdn.get(fq)
        if dom is None:
            self.err(f"{where}: DN {dn!r} points at unknown domain {fq!r}")
            return
        if expect is not None and dom != expect:
            self.err(f"{where}: DN {dn!r} is in {dom}, expected {expect}")
        if check_ous:
            for p in dn.split(","):
                k, _, v = p.strip().partition("=")
                if k.lower() == "ou" and v.lower() not in self.ous[dom]:
                    self.err(f"{where}: DN {dn!r} uses OU {v!r} not defined in {dom} organisation_units")

    def ref(self, value, ctx: str | None, where: str, group_only: bool = False):
        if not isinstance(value, str) or not value.strip():
            return
        value = value.strip()
        if _DN.search(value) and "=" in value:
            self.check_dn(value, where, check_ous=True)
            return
        dom = ctx
        name = value
        if "\\" in value:
            pfx, name = value.split("\\", 1)
            if pfx.lower() in BUILTIN_PREFIXES:
                return
            dom = self.alias.get(pfx.lower())
            if dom is None:
                self.err(f"{where}: {value!r} uses unknown domain prefix {pfx!r}")
                return
        if dom not in self.domains:
            self.err(f"{where}: {value!r} has no resolvable domain")
            return
        low = name.lower()
        if low in BUILTIN_PRINCIPALS:
            return
        if group_only:
            if low not in self.groups[dom]:
                self.err(f"{where}: group {name!r} not defined in {dom}")
            return
        if low.endswith("$"):
            if low not in self.computers[dom]:
                self.err(f"{where}: computer/gMSA account {name!r} not found in {dom}")
            return
        if low not in self.users[dom] and low not in self.groups[dom]:
            self.err(f"{where}: {name!r} is neither a user nor a group of {dom}")

    def walk_refs(self, node, ctx: str, where: str):
        if isinstance(node, dict):
            for k, v in node.items():
                w = f"{where}.{k}"
                kl = k.lower()
                if kl in REF_KEYS and isinstance(v, str):
                    self.ref(v, ctx, w)
                elif kl in GROUP_REF_KEYS and isinstance(v, str):
                    self.ref(v, ctx, w, group_only=True)
                elif kl in SHARE_ACL_KEYS and isinstance(v, str):
                    for part in v.split(","):
                        self.ref(part, ctx, w)
                else:
                    self.walk_refs(v, ctx, w)
        elif isinstance(node, list):
            for i, x in enumerate(node):
                self.walk_refs(x, ctx, f"{where}[{i}]")

    # --------------------------------------------------------------- hosts
    def check_hosts(self):
        seen = {}
        for key, h in self.hosts.items():
            w = f"hosts.{key}"
            hn = h.get("hostname")
            if not isinstance(hn, str) or not hn:
                self.err(f"{w}: missing hostname")
            else:
                if len(hn) > HOSTNAME_MAX:
                    self.err(f"{w}: hostname {hn!r} is {len(hn)} chars (max {HOSTNAME_MAX})")
                if hn.lower() in seen:
                    self.err(f"{w}: hostname {hn!r} also used by hosts.{seen[hn.lower()]}")
                seen[hn.lower()] = key
            dom = h.get("domain")
            if h.get("workgroup") and dom is None:
                pass  # standalone workgroup host (extension ws-standalone): no domain by design
            elif dom not in self.domains:
                self.err(f"{w}: domain {dom!r} not in domains")
                dom = None
            if isinstance(h.get("path"), str):
                self.check_dn(h["path"], f"{w}.path", expect=dom)
            for grp, members in (h.get("local_groups") or {}).items():
                for i, m in enumerate(members or []):
                    self.ref(m, dom, f"{w}.local_groups.{grp}[{i}]")
            for k in ("Administrators", "Remote Desktop Users"):  # stray host-level lists (GOAD quirk)
                for i, m in enumerate(h.get(k) or []):
                    self.ref(m, dom, f"{w}.{k}[{i}]")
            for s in h.get("scripts") or []:
                if not (self.lab / "scripts" / s).is_file():
                    self.err(f"{w}.scripts: {s!r} not found in {self.lab.name}/scripts")
            vv = h.get("vulns_vars") or {}
            self.walk_refs({k: v for k, v in vv.items() if k != "files"}, dom, f"{w}.vulns_vars")
            for fk, f in (vv.get("files") or {}).items():
                src = f.get("src") if isinstance(f, dict) else None
                if src and not (self.lab / "files" / src).exists():
                    self.err(f"{w}.vulns_vars.files.{fk}: src {src!r} not found in {self.lab.name}/files")
            self.walk_refs(h.get("security_vars") or {}, dom, f"{w}.security_vars")
            if isinstance(h.get("mssql"), dict):
                self.check_mssql(h["mssql"], dom, f"{w}.mssql")

    def check_mssql(self, m: dict, dom, w: str):
        svc = m.get("svcaccount")
        if svc and dom and svc.lower() not in self.users[dom]:
            self.err(f"{w}.svcaccount: {svc!r} is not a user of {dom}")
        for i, s in enumerate(m.get("sysadmins") or []):
            self.ref(s, dom, f"{w}.sysadmins[{i}]")
        for k, v in (m.get("executeaslogin") or {}).items():
            self.ref(k, dom, f"{w}.executeaslogin key")
            self.ref(v, dom, f"{w}.executeaslogin[{k}]")
        for k, v in (m.get("executeasuser") or {}).items():
            if isinstance(v, dict):
                self.ref(v.get("user"), dom, f"{w}.executeasuser.{k}.user")
        fqdns = {f"{h.get('hostname', '')}.{h.get('domain', '')}".lower() for h in self.hosts.values()}
        for k, ls in (m.get("linked_servers") or {}).items():
            ds = ls.get("data_src")
            if ds and ds.lower() not in fqdns:
                self.err(f"{w}.linked_servers.{k}.data_src: {ds!r} is not hostname.domain of any host")
            for i, um in enumerate(ls.get("users_mapping") or []):
                self.ref(um.get("local_login"), dom, f"{w}.linked_servers.{k}.users_mapping[{i}].local_login")

    # ------------------------------------------------------------- domains
    def check_domains(self):
        sam_seen, sn_seen, grp_seen, nb_seen = {}, {}, {}, {}
        for d, dd in self.domains.items():
            w = f"domains.{d}"
            dc = dd.get("dc")
            if dc not in self.hosts:
                self.err(f"{w}.dc: host {dc!r} not in hosts")
            elif self.hosts[dc].get("domain") != d:
                self.err(f"{w}.dc: host {dc!r} is in domain {self.hosts[dc].get('domain')!r}")
            nb = (dd.get("netbios_name") or "").lower()
            if not nb:
                self.err(f"{w}: missing netbios_name")
            elif nb in nb_seen:
                self.err(f"{w}: netbios_name {nb!r} also used by {nb_seen[nb]}")
            nb_seen[nb] = d
            tr = dd.get("trust")
            if tr and tr not in self.domains:
                self.err(f"{w}.trust: {tr!r} not in domains")
            ca = dd.get("ca_server")
            if ca and not any(h.get("hostname", "").lower() == ca.lower() and h.get("domain") == d
                              for h in self.hosts.values()):
                self.err(f"{w}.ca_server: {ca!r} is not a host of {d}")
            if isinstance(dd.get("laps_path"), str):
                self.check_dn(dd["laps_path"], f"{w}.laps_path", expect=d)
            for i, r in enumerate(dd.get("laps_readers") or []):
                self.ref(r, d, f"{w}.laps_readers[{i}]")
            for o, od in (dd.get("organisation_units") or {}).items():
                if isinstance(od, dict) and od.get("path"):
                    self.check_dn(od["path"], f"{w}.organisation_units.{o}.path", expect=d)
            for scope, groups in (dd.get("groups") or {}).items():
                for g, gd in (groups or {}).items():
                    gw = f"{w}.groups.{scope}.{g}"
                    if g.lower() not in BUILTIN_PRINCIPALS:
                        if g.lower() in grp_seen:
                            self.err(f"{gw}: group name {g!r} also defined in {grp_seen[g.lower()]}")
                        grp_seen[g.lower()] = d
                    gd = gd or {}
                    if gd.get("managed_by"):
                        self.ref(gd["managed_by"], d, f"{gw}.managed_by")
                    for i, m in enumerate(gd.get("members") or []):
                        self.ref(m, d, f"{gw}.members[{i}]")
                    if gd.get("path"):
                        self.check_dn(gd["path"], f"{gw}.path", expect=d, check_ous=True)
            for g, members in (dd.get("multi_domain_groups_member") or {}).items():
                mw = f"{w}.multi_domain_groups_member.{g}"
                if g.lower() not in self.groups[d]:
                    self.err(f"{mw}: group {g!r} not defined in {d}")
                for i, m in enumerate(members or []):
                    self.ref(m, d, f"{mw}[{i}]")
            for a, ad in (dd.get("acls") or {}).items():
                for k in ("for", "to"):
                    self.ref((ad or {}).get(k), d, f"{w}.acls.{a}.{k}")
            for g, gd in (dd.get("gmsa") or {}).items():
                for hn in (gd or {}).get("gMSA_HostNames") or []:
                    if hn.lower() not in self.hostnames:
                        self.err(f"{w}.gmsa.{g}.gMSA_HostNames: {hn!r} is not a lab hostname")
            for sam, u in (dd.get("users") or {}).items():
                uw = f"{w}.users.{sam}"
                low = sam.lower()
                if low in sam_seen:
                    if low not in self.svc:
                        self.err(f"{uw}: sAMAccountName {sam!r} also used in {sam_seen[low]}")
                sam_seen[low] = d
                u = u or {}
                for i, g in enumerate(u.get("groups") or []):
                    self.ref(g, d, f"{uw}.groups[{i}]", group_only=True)
                if u.get("path"):
                    self.check_dn(u["path"], f"{uw}.path", expect=d, check_ous=True)
                if low in self.svc:
                    continue
                fn, sn = u.get("firstname"), u.get("surname")
                if not isinstance(fn, str) or not isinstance(sn, str) or not fn or not sn:
                    self.err(f"{uw}: missing firstname/surname")
                    continue
                want = f"{fn}.{sn}".lower()
                if low != want:
                    self.err(f"{uw}: sAMAccountName must be lowercase firstname.surname ({want!r})")
                if sn.lower() in sn_seen:
                    self.err(f"{uw}: surname {sn!r} also used by {sn_seen[sn.lower()]}")
                sn_seen[sn.lower()] = f"{d}/{sam}"


def _service_accounts_from_map(lab: Path) -> set[str]:
    p = lab / "rename-map.json"
    if not p.is_file():
        return set()
    try:
        obj = json.loads(p.read_text(encoding="utf-8"))
    except ValueError:
        return set()
    out = set()
    for e in obj.get("service_accounts", []) or []:
        name = e.get("new") if e.get("decision") == "rename" else e.get("old")
        if name:
            out.add(name)
    return out


def merge_recursive(base, over):
    """Ansible combine(recursive=True): dicts merge key by key, anything else replaces."""
    if not (isinstance(base, dict) and isinstance(over, dict)):
        return copy.deepcopy(over)
    out = copy.deepcopy(base)
    for k, v in over.items():
        out[k] = merge_recursive(out[k], v) if k in out else copy.deepcopy(v)
    return out


_MACHINE = re.compile(r"^\s*(\S+)(?:\s+\(([^)]*)\))?\s*$")


def _json_errors(root: Path, label: str) -> list[str]:
    errs = []
    for p in sorted(root.rglob("*.json")):
        try:
            json.loads(p.read_text(encoding="utf-8-sig"))
        except (ValueError, UnicodeDecodeError) as e:
            errs.append(f"{label}{p.relative_to(root).as_posix()}: invalid JSON: {e}")
    return errs


def _load_extension(ext: Path):
    """Return (errors, lab_extension dict or None, extension.json dict or None)."""
    tag = f"extension {ext.name}: "
    if not ext.is_dir():
        return [f"{tag}directory {ext.as_posix()} not found"], None, None
    errs = _json_errors(ext, f"extension {ext.name}/")
    if errs:
        return errs, None, None
    labx = None
    cfg_p = ext / "data" / "config.json"
    if cfg_p.is_file():
        obj = json.loads(cfg_p.read_text(encoding="utf-8-sig"))
        labx = obj.get("lab_extension") if isinstance(obj, dict) else None
        if not isinstance(labx, dict):
            return [f"{tag}data/config.json has no 'lab_extension' object"], None, None
    meta_p = ext / "extension.json"
    meta = json.loads(meta_p.read_text(encoding="utf-8-sig")) if meta_p.is_file() else None
    return [], labx, meta


def _check_machines(ext_name: str, meta, labx, hosts: dict) -> list[str]:
    """extension.json `machines` entries "key (hostname.domain)" must match the merged config."""
    if not isinstance(meta, dict) or not labx or not (labx.get("hosts")):
        return []  # machines of extensions without lab hosts (elk, wazuh...) are not in the config
    errs = []
    for entry in meta.get("machines") or []:
        w = f"extension {ext_name}: extension.json machines entry {entry!r}"
        m = _MACHINE.match(entry) if isinstance(entry, str) else None
        if not m:
            errs.append(f"{w}: unparseable")
            continue
        key, fqdn = m.group(1), m.group(2)
        if key not in (labx.get("hosts") or {}):
            errs.append(f"{w}: host key {key!r} is not a host of this extension's data/config.json")
            continue
        h = hosts.get(key) or {}
        want = f"{h.get('hostname', '')}.{h.get('domain', '')}"
        if h.get("workgroup") and h.get("domain") is None:
            want = f"{h.get('hostname', '')}, workgroup"
        if fqdn is not None and fqdn.lower() != want.lower():
            errs.append(f"{w}: says {fqdn!r} but the config gives {want!r}")
    return errs


def check_lab(lab, service_accounts=None, extensions=()) -> list[str]:
    """Check lab_dir; with extensions (extension dirs), check the lab config with
    each extension's data/config.json lab_extension merged in, as the extension
    playbooks do (lab|combine(lab_extension, recursive=True))."""
    lab = Path(lab)
    errors = _json_errors(lab, "")
    cfg_p = lab / "data" / "config.json"
    if not cfg_p.is_file():
        return errors + [f"{cfg_p.relative_to(lab).as_posix()}: missing"]
    if any(e.startswith("data/config.json:") for e in errors):
        return errors
    cfg = json.loads(cfg_p.read_text(encoding="utf-8-sig"))
    loaded = []
    for ext in extensions:
        ext = Path(ext)
        errs, labx, meta = _load_extension(ext)
        errors += errs
        if errs:
            continue
        if labx:
            cfg = {**cfg, "lab": merge_recursive(cfg.get("lab", {}), labx)}
        loaded.append((ext.name, meta, labx))
    if service_accounts is None:
        service_accounts = _service_accounts_from_map(lab)
    c = _Checker(lab, cfg, set(service_accounts))
    c.check_hosts()
    c.check_domains()
    for name, meta, labx in loaded:
        errors += _check_machines(name, meta, labx, c.hosts)
    return errors + c.errors


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("lab")
    ap.add_argument("--service-account", action="append",
                    help="exempt from name rules (default: service_accounts of <lab>/rename-map.json)")
    ap.add_argument("--extension", action="append", default=[], metavar="EXT_DIR",
                    help="extension directory whose data/config.json lab_extension is merged into "
                         "the lab config before checking (repeatable); extension.json machines are checked too")
    a = ap.parse_args(argv)
    errs = check_lab(Path(a.lab), a.service_account, extensions=[Path(e) for e in a.extension])
    for e in errs:
        print(f"ERROR: {e}")
    if errs:
        print(f"FAILED: {len(errs)} error(s)")
        return 1
    print("OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
