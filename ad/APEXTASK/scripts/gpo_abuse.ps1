Install-WindowsFeature -Name GPMC
$gpo_exist = Get-GPO -Name "EngineeringWallpaper" -erroraction ignore

if ($gpo_exist) {
    # Do nothing
    #Remove-GPO -Name "EngineeringWallpaper"
    #Remove the link of the GPO Remove-EngineeringWallpaper if it exists
    #Remove-GPLink -Name "EngineeringWallpaper" -Target "DC=emea,DC=apextask,DC=net" -erroraction 'silentlycontinue'
} else {
    New-GPO -Name "EngineeringWallpaper" -comment "Change Wallpaper"
    New-GPLink -Name "EngineeringWallpaper" -Target "DC=emea,DC=apextask,DC=net"

    #https://www.thewindowsclub.com/set-desktop-wallpaper-using-group-policy-and-registry-editor
    Set-GPRegistryValue -Name "EngineeringWallpaper" -key "HKEY_CURRENT_USER\Control Panel\Colors" -ValueName Background -Type String -Value "100 175 200"
    #Set-GPPrefRegistryValue -Name "EngineeringWallpaper" -Context User -Action Create -Key "HKEY_CURRENT_USER\Software\Microsoft\Windows\CurrentVersion\Policies\System" -ValueName Wallpaper -Type String -Value "C:\tmp\GOAD.png"

    Set-GPRegistryValue -Name "EngineeringWallpaper" -key "HKEY_CURRENT_USER\Control Panel\Desktop" -ValueName Wallpaper -Type String -Value ""
    #Set-GPPrefRegistryValue -Name "EngineeringWallpaper" -Context User -Action Create -Key "HKEY_CURRENT_USER\Software\Microsoft\Windows\CurrentVersion\Policies\System" -ValueName WallpaperStyle -Type String -Value "4"

    Set-GPRegistryValue -Name "EngineeringWallpaper" -Key "HKEY_LOCAL_MACHINE\Software\Policies\Microsoft\Windows NT\CurrentVersion\WinLogon" -ValueName SyncForegroundPolicy -Type DWORD -Value 1

    # Allow samuel.bauer to Edit Settings of the GPO
    # https://learn.microsoft.com/en-us/powershell/module/grouppolicy/set-gppermission?view=windowsserver2022-ps
    Set-GPPermissions -Name "EngineeringWallpaper" -PermissionLevel GpoEditDeleteModifySecurity -TargetName "samuel.bauer" -TargetType "User"
}