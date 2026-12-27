# APEXTASK Lab Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Produce `ad/APEXTASK`, a scripted-rename copy of GOAD with new domains/hosts/users/groups, an old-to-new mapping record, and a standalone workgroup Windows endpoint extension, deployable to Azure.

**Architecture:** One mapping file (`ad/APEXTASK/rename-map.yml`) drives `scripts/rename_lab.py`, which copies `ad/GOAD` (and chosen extensions) to new locations and rewrites text content; a leftover scan and config consistency check gate the result. Upstream `ad/GOAD`, `extensions/*` originals stay untouched; shared `ansible/` roles change only by parameterising hardcoded GOAD strings with GOAD-equal defaults.

**Tech Stack:** Python 3 (stdlib + PyYAML if already in pyproject, else JSON map), pytest for the rename engine tests, Ansible/Terraform files as data, Azure provider.

**Spec:** `docs/apextask-lab-design.md`

## Global Constraints
- All files live under `C:\Research\GOAD-ATLab` (nothing under any `superpowers` folder).
- `ad/GOAD` and upstream extension directories are never modified (verify with `git diff --stat -- ad/GOAD extensions/<original>` empty).
- Domains: sevenkingdoms.local->apextask.net (APEXTASK), north.sevenkingdoms.local->emea.apextask.net (EMEA), essos.local->apexjobs.net (APEXJOBS).
- Hosts: kingslanding->apextask-dc1, winterfell->emea-dc1, castelblack->emea-sql1, meereen->apexjobs-dc1, braavos->apexjobs-ca1, casterlyrock->apextask-ws1, new standalone `apextask-byod1`. Max 15 chars.
- Inventory keys/Terraform resource labels (`dc01`, `srv02`, ...) unchanged.
- Every user has a unique family name across all domains; groups are functional names, all distinct (tables in the spec are the source of truth; copy them verbatim into `rename-map.yml`).
- Password equal to old username becomes new username; themed passwords replaced by equally crackable non-themed values, all logged in `RENAME-MAP.md`.
- Generic service account names (e.g. `sql_svc`) stay; themed ones are renamed.
- Azure is the only validated provider; standalone endpoint IP `{{ip_range}}.33`, Windows 10 22h2 image as in `extensions/ws01/providers/azure/windows.tf`, Standard_B2s, workgroup, local `localadmin` + `kevin.walsh`.

## Review Focus
- JSON-escaped backslash forms (`sevenkingdoms\\robert.baratheon`) are rewritten in every escaping level.
- DN forms (`DC=north,DC=sevenkingdoms,DC=local`, `OU=Vale,...`) rewritten consistently with DNS forms.
- Substring collisions (`north` inside `northern`, `Ess0s` inside a password, `Stark` in `StarkWallpaper`) neither missed nor over-replaced.
- Case variants (NETBIOS upper `NORTH`, Capitalized, lower) all map.
- Binary/archive files are reported, never silently skipped.
- Re-running on an already-renamed tree is a no-op and plain GOAD still loads.

---

### Task 1: Rename engine with tests

**Files:**
- Create: `scripts/rename_lab.py`, `tests/test_rename_lab.py`

**Interfaces:**
- Produces: `apply_map(text: str, mapping: list[tuple[str, str]]) -> str` (longest-key-first, whole-token aware where a key is alphanumeric, literal for keys with punctuation; adds lower/UPPER/Capitalized variants for alphabetic keys); `rename_tree(src: Path, dst: Path, mapping, text_exts: set[str]) -> Report` (copies, rewrites text files and file/dir names, collects `binary_files: list[Path]`); `scan_leftovers(root: Path, old_keys: list[str], allow: list[str]) -> list[Hit]`.

- [ ] **Step 1: Write failing tests** in `tests/test_rename_lab.py`: `test_longest_first` (`north.sevenkingdoms.local` -> `emea.apextask.net` while `sevenkingdoms.local` alone -> `apextask.net`), `test_netbios_case` (`NORTH\\jon.snow` -> `EMEA\\marco.rossi`, JSON-escaped and plain), `test_dn_form` (`DC=north,DC=sevenkingdoms,DC=local` -> `DC=emea,DC=apextask,DC=net`), `test_substring_safety` (`northern` untouched), `test_file_and_dir_names_renamed`, `test_binary_reported`, `test_idempotent` (second run on output yields identical tree), `test_leftover_scan_flags_old_name`.
- [ ] **Step 2: Run** `python -m pytest tests/test_rename_lab.py -v`. Expected: FAIL (module missing).
- [ ] **Step 3: Implement** the three functions above in `scripts/rename_lab.py` plus a CLI (`--map`, `--src`, `--dst`, `--allow-file`) that exits non-zero on leftover hits or invalid JSON.
- [ ] **Step 4: Run** the tests. Expected: all PASS.
- [ ] **Step 5: Commit** `feat: add lab rename engine`.

### Task 2: Inventory every themed string and write the full map

**Files:**
- Create: `ad/APEXTASK/rename-map.yml`, `scripts/gen_rename_md.py`, `ad/APEXTASK/RENAME-MAP.md`

**Interfaces:**
- Consumes: spec tables (domains, hosts, users, groups, OUs).
- Produces: `rename-map.yml` with sections `domains`, `netbios`, `hosts`, `users`, `groups`, `ous`, `service_accounts` (key, keep|rename, new), `passwords` (old, new, reason), `other` (SPNs, shares, web/SYSVOL text, ADCS CA/template names, file names such as `arya.txt`, descriptions); `gen_rename_md.py` renders it to `RENAME-MAP.md`.

- [ ] **Step 1: Enumerate** every distinct themed token in `ad/GOAD/{data,files,scripts,providers}`, `extensions/{ws01,exchange,lx01,elk,wazuh,guacamole}`, and the `ansible/roles` hits (`gpo_remove`, `mssql`, `acl`, `parent_child_dns`, `proxy_server`); save the raw list to `docs/apextask-inventory.txt`.
- [ ] **Step 2: Write `rename-map.yml`** with the spec's tables verbatim plus decisions for everything found (service accounts keep/rename, themed passwords, SPNs, shares, CA/template names, file names, free text).
- [ ] **Step 3: Implement `gen_rename_md.py`** and generate `RENAME-MAP.md` (tables old -> new for domains, hosts, users, groups, OUs, service accounts, passwords, other).
- [ ] **Step 4: CHECKPOINT: show `RENAME-MAP.md` to the user and wait for approval.** No later task runs before this approval.
- [ ] **Step 5: Commit** `feat: add APEXTASK rename map`.

### Task 3: Shared role parameterisation

**Files:**
- Modify: `ansible/roles/settings/gpo_remove/files/remove-gpo.ps1`, plus other shared-role hits from Task 2's inventory.

**Interfaces:**
- Produces: variables with defaults equal to current GOAD values (e.g. `gpo_remove_ou_dn`, `gpo_wallpaper_name`), overridable from lab `data/config.json` or lab-level ansible vars.

- [ ] **Step 1:** For each shared-role hit, replace the hardcoded string with a variable whose default is the exact old string; confirm `git diff` shows no behaviour change for GOAD (defaults identical).
- [ ] **Step 2:** Set the APEXTASK values in the lab config/vars (done after Task 4 creates the lab).
- [ ] **Step 3: Commit** `refactor: parameterise GOAD-specific names in shared roles`.

### Task 4: Generate `ad/APEXTASK`

**Files:**
- Create: `ad/APEXTASK/**` (generated), `scripts/apextask_build.sh` (one command re-running copy + rename + scan)

**Interfaces:**
- Consumes: Task 1 CLI, Task 2 map.

- [ ] **Step 1:** Run the CLI `--src ad/GOAD --dst ad/APEXTASK`; handle files reported as binary/archive (unpack/rename/repack or report to the user per the spec).
- [ ] **Step 2: Cross-check script** (`scripts/check_lab_consistency.py`, with a test): every user referenced in `groups`, `acls`, `local_groups`, `multi_domain_groups_member`, `vulns_vars` exists; every host's `domain` exists; every user's new surname is unique; no group name collision across domains. Expected output: `OK`.
- [ ] **Step 3: Leftover scan** over `ad/APEXTASK` with all old keys from the map. Expected: 0 hits (or only documented allow-list entries) and a printed list of uninspected files.
- [ ] **Step 4:** Confirm `git diff --stat -- ad/GOAD` is empty, then **Commit** `feat: generate APEXTASK lab`.

### Task 5: Renamed extension copies

**Files:**
- Create: `extensions/apextask-ws1/`, `apextask-exchange/`, `apextask-lx01/`, `apextask-elk/`, `apextask-wazuh/`, `apextask-guacamole/` (generated from originals via the same engine), each with `extension.json` `compatibility: ["APEXTASK"]` and lab-consistent hostnames.

- [ ] **Step 1:** Extend `apextask_build.sh` to copy+rename each extension; set `name` fields to the prefixed id.
- [ ] **Step 2:** Leftover scan over the new extension dirs: 0 hits.
- [ ] **Step 3:** Confirm originals untouched (`git diff --stat -- extensions/ws01 extensions/exchange extensions/lx01 extensions/elk extensions/wazuh extensions/guacamole` empty). **Commit** `feat: add APEXTASK extension copies`.

### Task 6: Standalone workgroup endpoint extension

**Files:**
- Create: `extensions/ws-standalone/{extension.json,data/config.json,providers/azure/windows.tf,ansible/install.yml,ansible/ansible.cfg,inventory,README.md}` (modelled on `extensions/ws01`), and stub provider dirs only if goad requires them.

**Interfaces:**
- Produces: host key `byod1`, hostname `apextask-byod1`, Azure entry `{ name="byod1", publisher="MicrosoftWindowsDesktop", offer="office-365", windows_sku="win10-22h2-avd-m365", private_ip_address="{{ip_range}}.33", size="Standard_B2s", password=<generated> }`, `extension.json` `compatibility: ["APEXTASK"]`.

- [ ] **Step 1:** Read how `ws01`'s `install.yml` and `data/config.json` are consumed (`goad/extension.py`) and write the same shape without a `domain` / domain-join step; local accounts `localadmin` (administrator) and `kevin.walsh` (standard).
- [ ] **Step 2:** Add DNS: Azure NIC/VNet DNS server `{{ip_range}}.10`, plus an in-VM static DNS task for DHCP providers.
- [ ] **Step 3:** Verify `{{ip_range}}.33` unused across all providers' IP plans (grep) and validate JSON/YAML parse.
- [ ] **Step 4: Commit** `feat: add standalone workgroup endpoint extension`.

### Task 7: Azure provider and end-to-end verification

**Files:**
- Modify (generated output review): `ad/APEXTASK/providers/azure/*`, `ad/APEXTASK/data/inventory`.

- [ ] **Step 1:** Review Azure `windows.tf`/`linux.tf` hostnames/`name` values match the host table and fit NetBIOS limits.
- [ ] **Step 2:** Run `python goad.py` non-interactively (or import `goad.labs`) to confirm `APEXTASK` and the new extensions are discovered and the config loads; fix discovery issues.
- [ ] **Step 3:** If `terraform` is available run `terraform init -backend=false && terraform validate` on the Azure template output; if not, state that this was not run.
- [ ] **Step 4:** Full leftover scan across `ad/APEXTASK`, new extensions, parameterised roles; `python -m pytest tests -v` all PASS; `git diff --stat -- ad/GOAD` empty.
- [ ] **Step 5:** Write `ad/APEXTASK/README.md` (topology, how to rebuild with `scripts/apextask_build.sh`, where the map is), **Commit** `docs: add APEXTASK README`.

## Self-review notes
- Spec coverage: layout/engine (T1, T4), map and review checkpoint (T2), shared-role call (T3), extension copies (T5), standalone endpoint (T6), Azure/verification (T7).
- Not run in this environment: actual Azure deployment (out of scope; costs money) and terraform validation unless installed.
