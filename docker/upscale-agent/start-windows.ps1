# Start the YAMM upscale agent natively on Windows (called by the scheduled task that
# install-windows.ps1 registers; can also be run by hand to see its output).
# Config: config\upscale-agent.json of the project (see upscale-agent.windows.json).
$ErrorActionPreference = "Stop"
$root = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
Set-Location $root
$env:YAMM_CONFIG = Join-Path $root "config\upscale-agent.json"
& uv run --no-default-groups yamm-upscale-agent
exit $LASTEXITCODE
