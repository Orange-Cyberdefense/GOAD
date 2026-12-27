# https://learn.microsoft.com/fr-fr/troubleshoot/windows-server/user-profiles-and-logon/turn-on-automatic-logon
if(-not(query session lukas.weber /server:emea-sql1)) {
  #kill process if exist
  Get-Process mstsc -IncludeUserName | Where {$_.UserName -eq "EMEA\lukas.weber"}|Stop-Process
  #run the command
  mstsc /v:emea-sql1
}