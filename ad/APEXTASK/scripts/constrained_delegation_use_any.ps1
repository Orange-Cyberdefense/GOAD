Set-ADUser -Identity "marco.rossi" -ServicePrincipalNames @{Add='CIFS/corpdocs.emea.apextask.net'}
Get-ADUser -Identity "marco.rossi" | Set-ADAccountControl -TrustedToAuthForDelegation $true
Set-ADUser -Identity "marco.rossi" -Add @{'msDS-AllowedToDelegateTo'=@('CIFS/emea-dc1.emea.apextask.net','CIFS/emea-dc1')}