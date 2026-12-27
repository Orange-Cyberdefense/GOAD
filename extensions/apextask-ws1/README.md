# WS01 extension (Workstation 01)

- Extension Name: apextask-ws1
- Description: Add a Windows 10 workstation to the APEXTASK lab in the domain apextask.net
- Machine name : {{lab_name}}-WS01
- Compatible with labs :
  - APEXTASK

- Lab infos:
  - hostname: apextask-ws1 
  - Users:
    - Administrators :
      - william.hayes
      - james.foster
    - RDP Users:
      - Finance group

- Features :
  - run_as_ppl
  - powershell restricted
  - asr rules :
    - block lsass stealing
    - block PSExec and WMI

- Providers:
  - aws doesn't provide windows10 ami. you can still install ws01 but a windows server 2019 will be used instead

## prerequisites

On ludus prepare template :
```
ludus templates add -d win10-21h1-x64-enterprise
ludus templates build
```

## Install

```
instance_id> install_extension apextask-ws1
```

## Uninstall

- Not implemented yet

## credits:
- asr rules implementation : https://github.com/zuesdevil (https://github.com/Orange-Cyberdefense/GOAD/pull/172)
