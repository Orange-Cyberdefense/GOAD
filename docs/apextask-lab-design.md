# APEXTASK lab: renamed GOAD fork for purple team detection engineering

## Intent
A practice lab for advanced purple team research, deployed to Azure. It is the full GOAD
topology (3 domains, 2 forests, 5 VMs) with all Game of Thrones identities replaced by
realistic enterprise names, plus one Windows endpoint that is NOT domain-joined but sits
in the same virtual network. Primary use: detection engineering (run attack paths, write
and tune detections). Realistic names make telemetry resemble production.

## Goals
- New lab `ad/APEXTASK`, copied from `ad/GOAD`; `ad/GOAD` stays untouched so upstream merges stay clean.
- Every domain, host, user, group, OU, share, SPN/credential string and web/SYSVOL content
  string renamed consistently. Vulnerabilities, ACL paths, trusts and attack chains behave as in GOAD.
- A **scripted, repeatable rename** driven by one mapping file, which is also the permanent
  old-to-new record (hard requirement from the user).
- Standalone workgroup Windows endpoint, same VNet/subnet as the lab, delivered as an extension.
- Azure provider works for the new lab and the extension.

## Non-goals
- No new vulnerabilities, no changes to attack paths, no new logging/EDR stack this iteration
  (existing `elk`/`wazuh` extensions are only made compatible with the new lab name).
- Other providers (aws, proxmox, vmware, virtualbox, ludus) are renamed by the same script
  but not tested; Azure is the only validated target.
- No actual deployment by the builder unless the user asks (costs Azure money).

## Anti-goals (failure even if it "works")
- Any leftover Game of Thrones name in the new lab or its extensions.
- Breaking a vuln that depends on a name (e.g. password equals username, SPN/host-name based
  credentials, share ACLs, DNS/trust names).
- Editing `ad/GOAD` or other upstream labs.

## Approaches considered (user chose #1)
1. **New lab folder + one-shot scripted rename from a mapping file (chosen).** Clean upstream, repeatable, auditable mapping. Cost: a second copy of the lab in the repo.
2. Rename in place in `ad/GOAD`: simplest, but constant upstream merge conflicts and loses the reference copy.
3. Edit only `config.json`: leaves old names in scripts/files; breaks or leaks. Rejected.

## Design

### Layout (all inside the project root)
- `ad/APEXTASK/` : copy of `ad/GOAD` after rename (data, files, scripts, providers).
- `ad/APEXTASK/rename-map.yml` : the single source of truth (old -> new, by category).
- `ad/APEXTASK/RENAME-MAP.md` : human-readable table generated from the yml (the mapping record).
- `scripts/rename_lab.py` : applies the map (copy source lab, rewrite, report). Idempotent; re-runnable from a fresh copy when the map changes.
- `extensions/ws-standalone/` : the workgroup endpoint extension.
- `docs/apextask-lab-design.md` : this document.

### Rename engine rules (my calls)
- Replace longest strings first; handle case variants (lower `north`, upper `NORTH` NetBIOS, Capitalized, `DC=north,DC=...` DN form, escaped `\\` forms in JSON).
- Applies to text files only (json, ps1, tf, yml, ini, inventory, html, txt, cfg); binaries are listed and reviewed by hand.
- Ends with a leftover scan: grep for every old key across the new lab and extensions; any hit fails the run. Also validates JSON parses.
- Passwords that equal the old username (e.g. `hodor`) are changed to equal the new username so the weak-password vulnerability is preserved. Other passwords unchanged, except themed ones (see calls below).
- Service accounts already generic (`sql_svc`) keep their names. Generic non-themed words (`Domain Admins`, `Administrators`) untouched.
- Group/OU/description strings that reference the old theme are renamed via the map; free-text flavour (e.g. descriptions, the IIS site content, `arya.txt`) rewritten to fit new names.

### Domains (my proposals)
| Old | New | NetBIOS |
|---|---|---|
| sevenkingdoms.local | apextask.net | APEXTASK |
| north.sevenkingdoms.local | emea.apextask.net | EMEA |
| essos.local | apexjobs.net (separate forest, trusted, like a partner/acquired company) | APEXJOBS |

Note: `.net` names are routable. Fine inside a lab (AD DNS is authoritative internally), but the lab must not be exposed so that internal names could clash with real public DNS for apextask.net.

### Hosts (NetBIOS limit 15 chars)
| Old key | Old name | New name | Role |
|---|---|---|---|
| dc01 | kingslanding | apextask-dc1 | root DC, ADCS |
| dc02 | winterfell | emea-dc1 | child DC |
| srv02 | castelblack | emea-sql1 | IIS + MSSQL |
| dc03 | meereen | apexjobs-dc1 | second forest DC |
| srv03 | braavos | apexjobs-ca1 | ADCS + MSSQL |
| ext ws01 | casterlyrock | apextask-ws1 | hardened domain workstation (existing extension, renamed copy) |
| new | n/a | apextask-byod1 | standalone workgroup endpoint |

Inventory keys (`dc01`, `srv02`...) stay as they are (internal ids used by goad/ansible); only hostnames change.

### Users (`first.last`; every user has a unique family name across all domains)
US names for apextask.net, European for emea and apexjobs.net.

Root domain (apextask.net): tywin.lannister->william.hayes, jaime.lannister->james.foster, cersei.lannister->claire.dawson, tyron.lannister->thomas.grant, robert.baratheon->robert.mitchell, joffrey.baratheon->jack.sullivan, renly.baratheon->ryan.cooper, stannis.baratheon->steven.harper, petyer.baelish->peter.bennett, lord.varys->victor.reed, maester.pycelle->paul.sanders.

Child (emea.apextask.net): arya.stark->emma.keller, eddard.stark->hans.schneider, catelyn.stark->greta.fischer, robb.stark->lukas.weber, sansa.stark->sophie.wagner, brandon.stark->felix.becker, rickon.stark->jonas.hoffmann, hodor->hugo.meyer, jon.snow->marco.rossi, samwell.tarly->samuel.bauer, jeor.mormont->jens.richter.

Second forest (apexjobs.net): daenerys.targaryen->diana.moreau, viserys.targaryen->victor.laurent, khal.drogo->klaus.brandt, jorah.mormont->joris.vandenberg, missandei->mia.andersson, drogon->dragan.novak.

Service accounts: kept as they are when the name is a generic domain-style name (e.g. `sql_svc`); renamed only if the name belongs to the Game of Thrones theme. The builder lists every service account/gMSA/SPN-bearing account in the map with a keep/rename decision.

### Groups and OUs (functional names, all distinct across domains; no family-name groups)
Built-in groups (`Domain Admins`, `Administrators`, `Remote Desktop Users`) are untouched.

| Domain | Old | New |
|---|---|---|
| apextask.net | Lannister | Finance |
| | Baratheon | Operations |
| | Small Council | Executive Committee |
| | DragonStone | Remote Access |
| | KingsGuard | Security Operations |
| | DragonRider | Platform Admins |
| | AcrossTheNarrowSea (domain local) | Partner Access |
| emea.apextask.net | Stark | Engineering |
| | Night Watch | Field Operations |
| | Mormont | Site Reliability |
| | AcrossTheSea (domain local) | Corporate Access |
| apexjobs.net | greatmaster (universal) | Executive Leadership |
| | Targaryen | Consulting |
| | Dothraki | Field Contractors |
| | Dragons | Platform Services |
| | QueenProtector | Executive Protection |
| | DragonsFriends (domain local) | Resource Share Users |
| | Spys (domain local) | Auditors |

OUs in apextask.net: Vale->Headquarters, IronIslands->Logistics, Riverlands->Sales, Crownlands->Corporate, Stormlands->Facilities, Westerlands->Treasury, Reach->Marketing, Dorne->Legal.

The user reviews the generated `RENAME-MAP.md` before the rename is applied to the real tree.

### Standalone endpoint (my calls, change if wrong)
- Extension `ws-standalone`, modelled on `extensions/ws01`: Windows 10 22h2 (same Azure image as ws01, known to exist), Standard_B2s, static IP in the lab subnet (`{{ip_range}}.33`), same VNet/NSG as the lab.
- Workgroup, no domain join, no domain GPOs; local admin `localadmin` and one local standard user `kevin.walsh`, passwords in the extension data like other lab passwords.
- DNS: points at `apextask-dc1` so it can resolve lab names (BYOD-over-VPN style); configurable.
- Not touched by domain playbooks; provisioned by its own `install.yml` over WinRM using local credentials.
- Compatible with the APEXTASK lab only (and listed in extension.json).

## Verification
- Leftover scan: zero old-name hits in `ad/APEXTASK`, new extensions, and shared roles (or an explicit reviewed allow-list).
- All JSON parses; `config.json` cross-references resolve (every user in group/ACL/local_groups exists, every host domain exists).
- `terraform validate` on the Azure provider output if terraform is available.
- A dry-run of goad's lab loader (`goad.py` listing the lab and extension) if it works offline.

## User decisions after plan approval
- **sAMAccountName convention (user):** first name + first letter of the family name, lowercase (e.g. `emma.keller` -> `emmak`, `william.hayes` -> `williamh`). The unique family name is kept in the `surname`/display name; the `first.last` forms in the user tables above are the identity (given name + surname), and the account name derives from it by this rule. Passwords equal to the old username become the new sAMAccountName. The builder verifies all sAMAccountNames are unique and <= 20 chars, and `kevin.walsh` (local) follows the same rule (`kevinw`).
- **City/location values** (e.g. `city` fields): real European cities (London, Paris, Berlin, Madrid, Rome, Vienna, ...), one per former location, all distinct.
- Task 2 is split into 2a (inventory), 2b (map), 2c (generator + strict loader) after the first attempt was stopped by a safety check.

## Calls made after the builder review (mine; flagged for the user)
1. **Shared roles under `ansible/`** (e.g. `settings/gpo_remove/files/remove-gpo.ps1` hardcodes `OU=North,OU=kingdoms,DC=sevenkingdoms,DC=local` and `StarkWallpaper`): may be edited only to make GOAD-specific strings variable-driven with defaults equal to today's GOAD values, so plain GOAD keeps working. The leftover scan covers these roles too.
2. **Themed passwords** (`BurnThemAll!`, `GoldCrown`, `Dracarys`, `sa_P@ssw0rd!Ess0s`...): replaced with non-themed values of equivalent crackability, including copies in cross-linked MSSQL config. Every change is recorded in `RENAME-MAP.md`.
3. **Extensions stay usable with plain GOAD.** Upstream extensions are NOT edited. Needed ones (`ws01`, `exchange`, `lx01`, `elk`, `wazuh`, `guacamole`) get renamed copies under `extensions/` with an `apextask-` prefix, compatible with APEXTASK only.
4. **IP `.33`**: free among the Azure IPs checked (`.21`, `.31`, `.32`, `.50`-`.52`, labs `.10`-`.12`, `.22`, `.23`); builder re-verifies for all providers. DNS set at NIC/VNet in Azure, static in-VM for DHCP providers.
5. **CA, template and certificate-subject names** (ADCS ESC paths) are renamed with the domains; `.local` -> `.net` also updates conditional forwarders, trust and SID-history scripts. No public DNS records; NSG exposure stays as GOAD's Azure defaults.
6. **Archives/binaries:** unpacked, renamed and repacked where feasible, otherwise reported to the user. The leftover scan lists files it could not inspect.
7. **Endpoint credentials:** generated by the builder. `kevin.walsh` is a deliberate local-only identity.
8. **Terraform:** inventory keys and resource labels unchanged; only `name`/hostname values change.

## Left to the builder
Complete group/OU mapping, how goad discovers labs/extensions, exact rename-script structure, Azure NSG/DNS details for the standalone endpoint.
