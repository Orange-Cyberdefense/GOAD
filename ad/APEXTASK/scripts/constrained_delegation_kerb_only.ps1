# https://www.thehacker.recipes/ad/movement/kerberos/delegations/constrained#without-protocol-transition
Set-ADComputer -Identity "emea-sql1$" -ServicePrincipalNames @{Add='HTTP/emea-dc1.emea.apextask.net'}
Set-ADComputer -Identity "emea-sql1$" -Add @{'msDS-AllowedToDelegateTo'=@('HTTP/emea-dc1.emea.apextask.net','HTTP/emea-dc1')}
# Set-ADComputer -Identity "emea-sql1$" -Add @{'msDS-AllowedToDelegateTo'=@('CIFS/emea-dc1.emea.apextask.net','CIFS/emea-dc1')}