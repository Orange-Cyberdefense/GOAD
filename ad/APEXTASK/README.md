# APEXTASK lab

Renamed variant of the GOAD lab for purple team / detection engineering research, deployed to Azure.
The attack paths are those of the original GOAD lab; only identities were renamed.

The lab files are **generated**. Do not hand-edit them. Change
`rename-map.json` (rendered as `RENAME-MAP.md`, the permanent old-to-new record) and rebuild:

```
bash scripts/apextask_build.sh
```

The build renames `ad/GOAD` into a staging directory, copies the result here (keeping
`rename-map.json`, `RENAME-MAP.md`, `data/shared_role_vars.yml` and this README), builds the
`extensions/apextask-*` copies, then runs the leftover scan and the consistency check. It must print `== build OK`.

## Topology

| Host | Domain | Role |
|---|---|---|
| apextask-dc1 | apextask.net (APEXTASK) | root DC, ADCS |
| emea-dc1 | emea.apextask.net (EMEA) | child DC |
| emea-sql1 | emea.apextask.net | IIS + MSSQL |
| apexjobs-dc1 | apexjobs.net (APEXJOBS) | DC of the second forest (trusted) |
| apexjobs-ca1 | apexjobs.net | ADCS + MSSQL |

Optional extensions (use the `apextask-` copies; upstream ones carry the original names):
`apextask-ws1` (hardened workstation), `apextask-exchange`, `apextask-lx01` (Linux),
`apextask-elk`, `apextask-wazuh`, `apextask-guacamole`.

`ws-standalone` adds **apextask-byod1**, a Windows 10 endpoint that is **not** domain-joined
(workgroup, local accounts `localadmin` and `kevin.walsh`) in the same subnet at `{{ip_range}}.33`;
its DNS points at apextask-dc1.

## Naming conventions

- Accounts are `first.last`, every family name is unique across all domains.
- US names in apextask.net, European names in emea.apextask.net and apexjobs.net.
- Groups and OUs have functional (department) names; none is shared between domains.
- Look up any old or new name in `RENAME-MAP.md`.

## Things to know

- Passwords are unchanged from GOAD except those that equalled the old username
  (they now equal the new username). Some therefore still hint at the old theme.
- The Azure/AWS VM admin user stays `goadmin` (created by the shared provider templates).
- `data/shared_role_vars.yml` holds APEXTASK values for the parameterised shared roles; it is not
  wired into goad.py, so pass it with `-e @ad/APEXTASK/data/shared_role_vars.yml` where those roles are used.
- Only Azure is validated by tests and static checks. Nothing has been deployed, and `terraform validate`
  was not run (terraform not available when this was built).
