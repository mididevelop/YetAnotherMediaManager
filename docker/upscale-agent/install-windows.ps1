<#
.SYNOPSIS
Set up the YAMM upscale agent natively on Windows (run in an administrator PowerShell).

.DESCRIPTION
- creates config\upscale-agent.json from upscale-agent.windows.json with a random
  AgentToken (an existing file is kept),
- registers the scheduled task "YAMM Upscale-Agent" that starts the agent hidden when
  you log on (and restarts it if it fails),
- allows TCP port <Port> through the Windows firewall, only from -AllowFrom,
- starts the agent.
The YAMM side then needs <Upscaler> AgentUrl http://<this PC>:<Port> and the same
AgentToken.

.EXAMPLE
powershell -ExecutionPolicy Bypass -File docker\upscale-agent\install-windows.ps1 -AllowFrom 192.168.1.20

.EXAMPLE
... -AllowFrom 192.168.1.20 -Uninstall      # remove task and firewall rule again
#>
param(
    # addresses that may reach the agent (e.g. the Debian server), comma separated
    [string[]]$AllowFrom = @(),
    [int]$Port = 8010,
    [switch]$Uninstall
)
$ErrorActionPreference = "Stop"
$TaskName = "YAMM Upscale-Agent"
$RuleName = "YAMM Upscale-Agent"

$admin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()
    ).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $admin) { throw "Please run this script in an administrator PowerShell." }

if ($Uninstall) {
    Stop-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
    Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false -ErrorAction SilentlyContinue
    Remove-NetFirewallRule -DisplayName $RuleName -ErrorAction SilentlyContinue
    Write-Host "Removed task and firewall rule '$TaskName' (config\upscale-agent.json stays)."
    exit 0
}
if (-not $AllowFrom) { throw "Name the computers that may use the agent: -AllowFrom <IP>[,<IP>]" }
if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
    throw "uv not found: install it first (https://docs.astral.sh/uv/) and open a new PowerShell."
}

$root = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
$config = Join-Path $root "config\upscale-agent.json"
if (Test-Path $config) {
    Write-Host "Keeping $config"
} else {
    $bytes = New-Object byte[] 32
    [Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
    $token = [Convert]::ToBase64String($bytes).TrimEnd("=").Replace("+", "-").Replace("/", "_")
    $template = Get-Content (Join-Path $PSScriptRoot "upscale-agent.windows.json") -Raw
    $text = $template.Replace("@TOKEN@", $token).Replace('"AgentPort": 8010', "`"AgentPort`": $Port")
    New-Item -ItemType Directory -Force (Split-Path $config) | Out-Null
    [IO.File]::WriteAllText($config, $text)   # UTF-8 without BOM
    Write-Host "Created $config"
}

Write-Host "Installing the Python environment (uv sync) ..."
Push-Location $root
try { & uv sync --no-default-groups; if ($LASTEXITCODE) { throw "uv sync failed" } }
finally { Pop-Location }

$start = Join-Path $PSScriptRoot "start-windows.ps1"
$action = New-ScheduledTaskAction -Execute "powershell.exe" -WorkingDirectory $root `
    -Argument "-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$start`""
$trigger = New-ScheduledTaskTrigger -AtLogOn -User "$env:USERDOMAIN\$env:USERNAME"
$settings = New-ScheduledTaskSettingsSet -ExecutionTimeLimit ([TimeSpan]::Zero) `
    -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1) `
    -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -MultipleInstances IgnoreNew
$principal = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" `
    -LogonType Interactive -RunLevel Limited
Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger `
    -Settings $settings -Principal $principal -Force | Out-Null
Write-Host "Registered scheduled task '$TaskName' (starts at logon)."

Remove-NetFirewallRule -DisplayName $RuleName -ErrorAction SilentlyContinue
New-NetFirewallRule -DisplayName $RuleName -Direction Inbound -Action Allow -Protocol TCP `
    -LocalPort $Port -RemoteAddress $AllowFrom -Profile Any | Out-Null
Write-Host "Firewall: port $Port open for $($AllowFrom -join ', ')."

Stop-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
Start-ScheduledTask -TaskName $TaskName
$ips = Get-NetIPAddress -AddressFamily IPv4 |
    Where-Object { $_.IPAddress -notlike "127.*" -and $_.IPAddress -notlike "169.254.*" -and
        $_.InterfaceAlias -notlike "vEthernet*" } |
    Select-Object -ExpandProperty IPAddress
$token = (Get-Content $config -Raw | ConvertFrom-Json).Upscaler.AgentToken
Write-Host ""
Write-Host "Agent started. On the YAMM server set in <Upscaler>:"
foreach ($ip in $ips) { Write-Host "  AgentUrl   http://${ip}:$Port" }
Write-Host "  AgentToken $token"
Write-Host "Test from there: curl -H 'Authorization: Bearer $token' http://<IP>:$Port/health"
Write-Host "Log: $root\var\logs\upscale_agent.log"
