# vmware bug to set the ip
# see : https://github.com/hashicorp/vagrant/issues/5000#issuecomment-258209286

param(
    [Parameter(Mandatory = $true)]
    [ValidatePattern('^\d{1,3}(\.\d{1,3}){3}$')]
    [string]$ip
)

$ErrorActionPreference = 'Continue'

# Identify the GOAD private adapter by its existing subnet lease (fallback to Ethernet1)
$subnetPrefix = ($ip -split '\.')[0..2] -join '.'
$nic = Get-NetIPAddress -AddressFamily IPv4 -ErrorAction SilentlyContinue |
    Where-Object { $_.IPAddress -like "$subnetPrefix.*" } |
    Select-Object -First 1

$ifName = if ($nic) { $nic.InterfaceAlias } else { 'Ethernet1' }

# Idempotency check: skip NIC reset if the target static IP is already assigned
if ($nic -and $nic.IPAddress -eq $ip -and $nic.PrefixOrigin -eq 'Manual') {
    Write-Output "Interface '$ifName' already configured with static IP $ip."
    exit 0
}

$helperPath = "C:\Windows\Temp\goad_apply_ip.ps1"
$helperScript = @"
Start-Sleep -Seconds 4
netsh.exe interface ip set address name="$ifName" static $ip 255.255.255.0
schtasks.exe /Delete /TN "GOAD-FixIP" /F 2>&1 | Out-Null
Remove-Item -Path "$helperPath" -Force -ErrorAction SilentlyContinue
"@

Set-Content -Path $helperPath -Value $helperScript -Encoding ASCII -Force

# Use a future start time (+2 min) so schtasks /Create emits zero warnings on stderr
$futureTime = (Get-Date).AddMinutes(2).ToString("HH:mm")
$action = "powershell.exe -NoProfile -ExecutionPolicy Bypass -File `"$helperPath`""

schtasks.exe /Create /TN "GOAD-FixIP" /TR $action /SC ONCE /ST $futureTime /RU SYSTEM /F 2>&1 | Out-Null
if ($LASTEXITCODE -ne 0) {
    throw "Failed to create scheduled task GOAD-FixIP (exit code $LASTEXITCODE)"
}

schtasks.exe /Run /TN "GOAD-FixIP" 2>&1 | Out-Null
if ($LASTEXITCODE -ne 0) {
    throw "Failed to run scheduled task GOAD-FixIP (exit code $LASTEXITCODE)"
}

Start-Sleep -Seconds 1
Write-Output "Scheduled static IP $ip on interface '$ifName' via Task Scheduler."
exit 0

