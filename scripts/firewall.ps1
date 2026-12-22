# Blocks the internet for every container, and lets the phone reach JARVIS at home only.
# Run it once, in a PowerShell window opened as administrator, while Docker Desktop is running:
#   powershell -ExecutionPolicy Bypass -File firewall.ps1
#
# The first two rules cover all containers on this laptop, not only JARVIS. For setup and updates:
#   Disable-NetFirewallRule -DisplayName "JARVIS: containers have no internet"      (afterwards: Enable-NetFirewallRule)
#Requires -RunAsAdministrator
$ErrorActionPreference = "Stop"

$docker = Get-Process com.docker.backend -ErrorAction SilentlyContinue | Select-Object -First 1 -ExpandProperty Path
if (-not $docker) { throw "Start Docker Desktop first, then run this script again." }

Get-NetFirewallRule -DisplayName "JARVIS: *" -ErrorAction SilentlyContinue | Remove-NetFirewallRule    # so it can run twice
New-NetFirewallRule -DisplayName "JARVIS: containers have no internet" -Direction Outbound -Program $docker -Action Block | Out-Null
New-NetFirewallRule -DisplayName "JARVIS: no phone sync on public Wi-Fi" -Direction Inbound -Program $docker -Profile Public -Action Block | Out-Null
New-NetFirewallRule -DisplayName "JARVIS: phone sync at home" -Direction Inbound -Protocol TCP -LocalPort 8444 -Profile Private -RemoteAddress LocalSubnet -Action Allow | Out-Null

Get-NetFirewallRule -DisplayName "JARVIS: *" | Format-Table DisplayName, Enabled, Direction, Action, Profile
Write-Host "Done. Now run scripts/verify_airgap.sh in Ubuntu. The last line must say: ok  Windows Firewall"
