<#
Run the frontend's npm commands inside a Node container (Node is not installed on this machine).

Usage (from the repo root, Docker Desktop running):
    scripts\fe.cmd install            # npm install
    scripts\fe.cmd test               # npm test (single run, no watch)
    scripts\fe.cmd build              # npm run build  -> frontend\dist
    scripts\fe.cmd dev                # dev server on http://localhost:5173
    scripts\fe.cmd preview            # build, then serve frontend\dist on http://localhost:4173
    scripts\fe.cmd run <npm args...>  # any other npm command, e.g.  run lint

node_modules lives in a Docker named volume (fast, and it keeps Windows files clean).
Reset it with:  docker volume rm seance-fe-node-modules
#>
param(
    [Parameter(Position = 0)][string]$Command = "help",
    [Parameter(ValueFromRemainingArguments = $true)][string[]]$Rest
)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$fe = Join-Path $root "frontend"
$image = "node:22-slim"
$volume = "seance-fe-node-modules"

if (-not (Test-Path $fe)) { Write-Error "frontend folder not found: $fe"; exit 2 }
if (-not (Get-Command docker -ErrorAction SilentlyContinue)) { Write-Error "docker not found on PATH"; exit 2 }

function Invoke-Node {
    param([string[]]$NpmArgs, [string[]]$Ports = @(), [switch]$Interactive)
    $dockerArgs = @("run", "--rm")
    if ($Interactive) { $dockerArgs += "-it" }
    foreach ($p in $Ports) { $dockerArgs += @("-p", $p) }
    $dockerArgs += @("-v", "$($fe):/app", "-v", "$($volume):/app/node_modules", "-w", "/app",
                     "-e", "CI=true", $image, "npm") + $NpmArgs
    & docker @dockerArgs
    exit $LASTEXITCODE
}

switch ($Command) {
    "install" { Invoke-Node -NpmArgs @("install") }
    "test"    { Invoke-Node -NpmArgs @("test", "--", "--run") }
    "build"   { Invoke-Node -NpmArgs @("run", "build") }
    "dev"     {
        # CI=true would stop interactive tools; the dev server does not need it, so drop it here
        $dockerArgs = @("run", "--rm", "-it", "-p", "5173:5173", "-v", "$($fe):/app", "-v", "$($volume):/app/node_modules",
                        "-w", "/app", $image, "npm", "run", "dev", "--", "--host", "0.0.0.0", "--port", "5173")
        & docker @dockerArgs
        exit $LASTEXITCODE
    }
    "preview" {
        $dockerArgs = @("run", "--rm", "-it", "-p", "4173:4173", "-v", "$($fe):/app", "-v", "$($volume):/app/node_modules",
                        "-w", "/app", $image, "sh", "-c", "npm run build && npm run preview -- --host 0.0.0.0 --port 4173")
        & docker @dockerArgs
        exit $LASTEXITCODE
    }
    "run"     { if (-not $Rest) { Write-Error "usage: fe run <npm args>"; exit 2 }; Invoke-Node -NpmArgs $Rest }
    default   { Get-Help $MyInvocation.MyCommand.Path; exit 0 }
}
