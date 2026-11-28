<#
  Inspect Chain developer commands for Windows without GNU make. Owner: P2.
  Same targets as the Makefile.

  Usage:  .\make.ps1 install
          .\make.ps1 test
          .\make.ps1 test tests/p2
          .\make.ps1 dev
  If scripts are blocked:  powershell -ExecutionPolicy Bypass -File .\make.ps1 test
#>
param(
    [Parameter(Position = 0)][string]$Target = "help",
    [Parameter(Position = 1, ValueFromRemainingArguments = $true)][string[]]$Rest = @()
)

$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
$Py = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"
$Port = if ($env:PORT) { $env:PORT } else { "8000" }

function Need-Venv {
    if (-not (Test-Path $Py)) { throw "No .venv found. Run: .\make.ps1 install" }
}
function Run([string]$exe, [string[]]$argv) {
    & $exe @argv
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
}

switch ($Target) {
    "help" {
        Write-Output "install | install-vision | install-report | dev | test [path] | test-contract | seed | demo | clean"
    }
    "install" {
        Run "py" @("-3.11", "-m", "venv", ".venv")
        Run $Py @("-m", "pip", "install", "--upgrade", "pip")
        Run $Py @("-m", "pip", "install", "-r", "requirements.txt")
    }
    "install-vision" { Need-Venv; Run $Py @("-m", "pip", "install", "-r", "requirements.txt", "-r", "requirements-vision.txt") }
    "install-report" { Need-Venv; Run $Py @("-m", "pip", "install", "-r", "requirements.txt", "-r", "requirements-report.txt") }
    "dev"            { Need-Venv; Run $Py @("-m", "uvicorn", "backend.app.main:app", "--reload", "--port", $Port) }
    "test"           { Need-Venv; Run $Py (@("-m", "pytest") + $Rest) }
    "test-contract"  { Need-Venv; Run $Py (@("-m", "pytest", "tests/contract") + $Rest) }
    "seed"           { Need-Venv; Run $Py @("scripts/seed_demo.py") }
    "demo"           { Need-Venv; Run $Py @("scripts/seed_demo.py"); Run $Py @("-m", "uvicorn", "backend.app.main:app", "--reload", "--port", $Port) }
    "clean" {
        Get-ChildItem -Recurse -Directory -Filter "__pycache__" | Where-Object { $_.FullName -notmatch "\\.venv\\" } | Remove-Item -Recurse -Force
        if (Test-Path ".pytest_cache") { Remove-Item -Recurse -Force ".pytest_cache" }
    }
    default { Write-Error "Unknown target '$Target'. Run .\make.ps1 help"; exit 1 }
}
